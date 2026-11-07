from __future__ import annotations

import csv
import io
import json
import stat
import zipfile
from pathlib import Path

from jsonschema import Draft202012Validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.lexicon_data import FUNCTIONS, STATUSES
from app.models import AudioFile, Card, CardGroup, Clip, Note, Project, StructureVersion, Transcript
from app.security import new_id, now_iso
from app.services.audio import sha256_bytes
from app.services.store import _add_ref, _set_characters, get_project

PROJECT_SCHEMA = {
    "type": "object",
    "required": ["schema_version", "project", "versions"],
    "properties": {
        "schema_version": {"const": 1},
        "project": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string", "minLength": 1, "maxLength": 200},
                "description": {"type": "string", "maxLength": 4000},
            },
        },
        "versions": {"type": "array", "maxItems": 40},
    },
}
VALIDATOR = Draft202012Validator(PROJECT_SCHEMA)
ALLOWED_SUFFIXES = {".json", ".wav", ".webm", ".mp4", ".m4a", ".ogg", ".bin"}


def export_project(db: Session, project_id: str, version_id: str | None = None) -> dict:
    project = get_project(db, project_id)
    versions = list(db.scalars(select(StructureVersion).where(StructureVersion.project_id == project.id).order_by(StructureVersion.created_at)))
    if version_id:
        versions = [item for item in versions if item.id == version_id]
        if not versions:
            raise AppError(404, "not_found", "没有这个结构版本")
    payload_versions = []
    for version in versions:
        groups = [
            {"name": group.name, "x": group.x, "y": group.y, "w": group.w, "h": group.h, "source_id": group.id}
            for group in db.scalars(select(CardGroup).where(CardGroup.version_id == version.id))
        ]
        cards = []
        for card in db.scalars(select(Card).where(Card.version_id == version.id).order_by(Card.sort_key)):
            from app.services.store import _characters

            cards.append(
                {
                    "scene_key": card.scene_key,
                    "sort_key": card.sort_key,
                    "script_no": card.script_no,
                    "title": card.title,
                    "logline": card.logline,
                    "logline_source": card.logline_source,
                    "emotion_key": card.emotion_key,
                    "emotion_name": card.emotion_name,
                    "emotion_source": card.emotion_source,
                    "emotion_locked": card.emotion_locked,
                    "dramatic_function": card.dramatic_function,
                    "importance": card.importance,
                    "status": card.status,
                    "hidden": card.hidden,
                    "deleted_at": card.deleted_at,
                    "layout": {"x": card.layout_x, "y": card.layout_y, "w": card.layout_w, "h": card.layout_h, "group_source_id": card.group_id},
                    "characters": _characters(db, card.id),
                    "resolve": {
                        "timeline_id": card.resolve_timeline_id,
                        "clip_id": card.resolve_clip_id,
                        "in_tc": card.resolve_in_tc,
                        "out_tc": card.resolve_out_tc,
                        "fps": card.resolve_fps,
                        "marker_color": card.resolve_marker_color,
                        "note": card.resolve_note,
                        "external": card.resolve_external or {},
                    },
                    "transcripts": [
                        {
                            "text": row.text,
                            "manually_edited": row.manually_edited,
                            "historical": row.historical,
                            "order_index": row.order_index,
                            "stitch_warning": row.stitch_warning,
                        }
                        for row in db.scalars(select(Transcript).where(Transcript.card_id == card.id))
                    ],
                    "notes": [
                        {"text": note.text, "source": note.source}
                        for note in db.scalars(select(Note).where(Note.card_id == card.id))
                    ],
                    "clips": [
                        {"sha256": clip.sha256, "mode": clip.mode, "state": clip.state, "mime": clip.mime, "duration_sec": clip.duration_sec}
                        for clip in db.scalars(select(Clip).where(Clip.card_id == card.id))
                    ],
                }
            )
        payload_versions.append(
            {
                "name": version.name,
                "description": version.description,
                "locked": version.locked,
                "groups": groups,
                "cards": cards,
            }
        )
    return {
        "schema_version": 1,
        "exported_at": now_iso(),
        "project": {"name": project.name, "description": project.description},
        "versions": payload_versions,
    }


def render_story(db: Session, project_id: str, version_id: str, kind: str) -> tuple[str, str, str]:
    project = get_project(db, project_id)
    version = db.get(StructureVersion, version_id)
    if version is None or version.project_id != project.id:
        raise AppError(404, "not_found", "没有这个结构版本")
    rows = []
    index = 0
    for card in db.scalars(select(Card).where(Card.version_id == version.id).order_by(Card.sort_key)):
        if card.deleted_at is not None:
            continue
        index += 1
        from app.services.store import _characters

        transcript = "\n".join(
            row.text
            for row in db.scalars(
                select(Transcript).where(Transcript.card_id == card.id, Transcript.historical.is_(False)).order_by(Transcript.order_index)
            )
        )
        notes = "；".join(note.text for note in db.scalars(select(Note).where(Note.card_id == card.id)) if note.text)
        rows.append(
            {
                "序号": index if not card.hidden else f"{index}（隐藏）",
                "剧本场号": card.script_no,
                "名称": card.title,
                "简介": card.logline,
                "情绪": card.emotion_name,
                "戏剧功能": FUNCTIONS.get(card.dramatic_function, card.dramatic_function),
                "重要度": card.importance,
                "状态": STATUSES.get(card.status, card.status),
                "人物": "、".join(_characters(db, card.id)),
                "剪辑备注": notes,
                "原始转写": transcript,
            }
        )
    if kind == "csv":
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()) if rows else ["序号"])
        writer.writeheader()
        writer.writerows(rows)
        return buffer.getvalue(), "text/csv; charset=utf-8", f"{project.name}-{version.name}.csv"
    if kind == "md":
        lines = [f"# {project.name}", "", f"结构版本：{version.name}", ""]
        for row in rows:
            lines.append(f"## {row['序号']} {row['名称'] or '未命名场次'}")
            lines.append("")
            lines.append(f"- 剧本场号：{row['剧本场号'] or '—'}")
            lines.append(f"- 简介：{row['简介'] or '—'}")
            lines.append(f"- 情绪：{row['情绪'] or '中性'}")
            lines.append(f"- 戏剧功能：{row['戏剧功能']}")
            lines.append(f"- 重要度：{row['重要度']}")
            lines.append(f"- 状态：{row['状态']}")
            lines.append(f"- 人物：{row['人物'] or '—'}")
            if row["剪辑备注"]:
                lines.append(f"- 剪辑备注：{row['剪辑备注']}")
            if row["原始转写"]:
                lines.append("")
                lines.append(row["原始转写"])
            lines.append("")
        return "\n".join(lines), "text/markdown; charset=utf-8", f"{project.name}-{version.name}.md"
    lines = [project.name, version.name, ""]
    for row in rows:
        lines.append(f"{row['序号']}\t{row['剧本场号']}\t{row['名称']}\t{row['简介']}\t{row['情绪']}\t{row['戏剧功能']}\t{row['人物']}")
    return "\n".join(lines), "text/plain; charset=utf-8", f"{project.name}-{version.name}.txt"


def export_zip(db: Session, settings, project_id: str) -> bytes:
    payload = export_project(db, project_id)
    shas = set()
    for version in payload["versions"]:
        for card in version["cards"]:
            for clip in card["clips"]:
                shas.add(clip["sha256"])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("project.json", json.dumps(payload, ensure_ascii=False, indent=2))
        manifest = []
        for sha in sorted(shas):
            audio = db.scalar(select(AudioFile).where(AudioFile.sha256 == sha))
            if audio is None:
                continue
            path = settings.data_dir / audio.rel_path
            if not path.exists():
                continue
            data = path.read_bytes()
            name = f"audio/{sha}"
            archive.writestr(name, data)
            manifest.append({"name": name, "sha256": sha, "size": len(data)})
        archive.writestr("manifest.json", json.dumps({"files": manifest}, ensure_ascii=False, indent=2))
    return buffer.getvalue()


def import_project_json(db: Session, settings, payload: dict, audio_bytes: dict[str, bytes] | None = None) -> Project:
    errors = sorted(VALIDATOR.iter_errors(payload), key=lambda item: list(item.path))
    if errors:
        raise AppError(400, "bad_json", "项目文件不符合 schema")
    if payload["schema_version"] != 1:
        raise AppError(400, "bad_schema", "不支持的 schema_version")
    audio_bytes = audio_bytes or {}
    project = Project(
        id=new_id(),
        name=payload["project"]["name"].strip(),
        description=(payload["project"].get("description") or "").strip(),
        revision=1,
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    db.add(project)
    db.flush()
    for raw_version in payload["versions"]:
        version = StructureVersion(
            id=new_id(),
            project_id=project.id,
            name=str(raw_version.get("name") or "导入版本")[:120],
            description=str(raw_version.get("description") or ""),
            locked=bool(raw_version.get("locked")),
            order_revision=1,
            layout_revision=1,
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        db.add(version)
        db.flush()
        group_map = {}
        for group in raw_version.get("groups") or []:
            gid = new_id()
            group_map[group.get("source_id")] = gid
            db.add(
                CardGroup(
                    id=gid,
                    version_id=version.id,
                    name=str(group.get("name") or "分组")[:120],
                    x=float(group.get("x") or 0),
                    y=float(group.get("y") or 0),
                    w=float(group.get("w") or 640),
                    h=float(group.get("h") or 480),
                    revision=1,
                )
            )
        for raw in raw_version.get("cards") or []:
            layout = raw.get("layout") or {}
            card = Card(
                id=new_id(),
                version_id=version.id,
                scene_key=str(raw.get("scene_key") or new_id()),
                sort_key=int(raw.get("sort_key") or 1024),
                script_no=str(raw.get("script_no") or "")[:40],
                title=str(raw.get("title") or "")[:200],
                logline=str(raw.get("logline") or ""),
                logline_source=raw.get("logline_source") or "auto",
                emotion_key=str(raw.get("emotion_key") or ""),
                emotion_name=str(raw.get("emotion_name") or "中性"),
                emotion_source=raw.get("emotion_source") or "auto",
                emotion_locked=bool(raw.get("emotion_locked")),
                dramatic_function=raw.get("dramatic_function") or "normal",
                importance=int(raw.get("importance") or 3),
                status=raw.get("status") or "draft",
                hidden=bool(raw.get("hidden")),
                deleted_at=raw.get("deleted_at"),
                layout_x=float(layout.get("x") or 0),
                layout_y=float(layout.get("y") or 0),
                layout_w=float(layout.get("w") or 280),
                layout_h=float(layout.get("h") or 188),
                group_id=group_map.get(layout.get("group_source_id")),
                revision=1,
                created_at=now_iso(),
                updated_at=now_iso(),
            )
            resolve = raw.get("resolve") or {}
            card.resolve_timeline_id = str(resolve.get("timeline_id") or "")
            card.resolve_clip_id = str(resolve.get("clip_id") or "")
            card.resolve_in_tc = str(resolve.get("in_tc") or "")
            card.resolve_out_tc = str(resolve.get("out_tc") or "")
            card.resolve_fps = str(resolve.get("fps") or "")
            card.resolve_marker_color = str(resolve.get("marker_color") or "")
            card.resolve_note = str(resolve.get("note") or "")
            card.resolve_external = resolve.get("external") if isinstance(resolve.get("external"), dict) else {}
            db.add(card)
            db.flush()
            _set_characters(db, project.id, card, list(raw.get("characters") or []))
            for row in raw.get("transcripts") or []:
                db.add(
                    Transcript(
                        id=new_id(),
                        card_id=card.id,
                        text=str(row.get("text") or ""),
                        manually_edited=bool(row.get("manually_edited")),
                        historical=bool(row.get("historical")),
                        order_index=int(row.get("order_index") or 0),
                        stitch_warning=bool(row.get("stitch_warning")),
                        meta={},
                        created_at=now_iso(),
                        updated_at=now_iso(),
                    )
                )
            for note in raw.get("notes") or []:
                db.add(Note(id=new_id(), card_id=card.id, text=str(note.get("text") or ""), source=note.get("source") or "typed", created_at=now_iso()))
            for clip in raw.get("clips") or []:
                sha = str(clip.get("sha256") or "")
                if len(sha) != 64:
                    continue
                audio = db.scalar(select(AudioFile).where(AudioFile.sha256 == sha))
                blob = audio_bytes.get(sha)
                if audio is None:
                    if blob is None:
                        continue
                    if sha256_bytes(blob) != sha:
                        raise AppError(400, "bad_audio", "导入的录音校验失败")
                    rel = f"audio/{sha[:2]}/{sha}.bin"
                    path = settings.data_dir / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(blob)
                    audio = AudioFile(id=new_id(), sha256=sha, rel_path=rel, mime=str(clip.get("mime") or ""), size_bytes=len(blob), duration_sec=clip.get("duration_sec"), created_at=now_iso())
                    db.add(audio)
                    db.flush()
                new_clip = Clip(
                    id=new_id(),
                    audio_id=audio.id,
                    card_id=card.id,
                    version_id=version.id,
                    project_id=project.id,
                    mode=clip.get("mode") or "append",
                    base_revision=1,
                    sha256=sha,
                    mime=str(clip.get("mime") or ""),
                    size_bytes=audio.size_bytes,
                    duration_sec=clip.get("duration_sec"),
                    state=clip.get("state") or "active",
                    created_at=now_iso(),
                )
                db.add(new_clip)
                _add_ref(db, audio.id, "clip", new_clip.id)
    db.flush()
    return project


def read_import_zip(data: bytes, settings) -> tuple[dict, dict[str, bytes]]:
    if len(data) > settings.import_max_bytes:
        raise AppError(400, "too_large", "导入包超过 5GB 上限")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise AppError(400, "bad_zip", "这不是有效的 zip") from exc
    infos = archive.infolist()
    if len(infos) > settings.import_max_files:
        raise AppError(400, "too_many_files", "文件数量超过上限")
    total = 0
    for info in infos:
        _reject_name(info)
        total += info.file_size
        if total > settings.import_max_bytes:
            raise AppError(400, "too_large", "解压后的大小超过上限")
    project_bytes = None
    audio: dict[str, bytes] = {}
    for info in infos:
        if info.is_dir():
            continue
        name = info.filename.replace("\\", "/")
        content = archive.read(info)
        if len(content) != info.file_size and info.file_size:
            pass
        if name == "project.json":
            project_bytes = content
        elif name == "manifest.json":
            continue
        elif name.startswith("audio/"):
            sha = Path(name).name
            if len(sha) != 64 or any(ch not in "0123456789abcdef" for ch in sha):
                raise AppError(400, "bad_path", "音频文件名必须是 SHA-256")
            if sha256_bytes(content) != sha:
                raise AppError(400, "bad_audio", "音频内容和文件名校验不一致")
            audio[sha] = content
        else:
            raise AppError(400, "bad_path", "压缩包里有不允许的路径")
    if project_bytes is None:
        raise AppError(400, "bad_zip", "压缩包里没有 project.json")
    try:
        payload = json.loads(project_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(400, "bad_json", "project.json 无法解析") from exc
    return payload, audio


def _reject_name(info: zipfile.ZipInfo) -> None:
    name = info.filename.replace("\\", "/")
    if not name or "\x00" in name or name.startswith("/") or name.startswith("../") or "/../" in f"/{name}/" or name.startswith(".."):
        raise AppError(400, "bad_path", "压缩包路径不安全")
    parts = Path(name).parts
    if ".." in parts or any(part.startswith("/") for part in parts):
        raise AppError(400, "bad_path", "压缩包路径不安全")
    mode = info.external_attr >> 16
    if mode and stat.S_ISLNK(mode):
        raise AppError(400, "symlink", "压缩包不允许包含符号链接")
    if name.endswith("/"):
        return
    suffix = Path(name).suffix.lower()
    if name not in {"project.json", "manifest.json"} and not name.startswith("audio/"):
        raise AppError(400, "bad_type", "压缩包包含不允许的文件")
    if suffix and name.startswith("audio/") and suffix not in ALLOWED_SUFFIXES and suffix != "":
        raise AppError(400, "bad_type", "音频扩展名不在白名单里")
