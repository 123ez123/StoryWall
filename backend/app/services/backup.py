from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import AudioFile, BackupRecord
from app.security import new_id, now_iso


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _backup_sqlite(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(src)
    target = sqlite3.connect(dest)
    try:
        source.execute("PRAGMA wal_checkpoint(FULL)")
        source.backup(target)
        check = target.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise AppError(500, "backup_corrupt", "备份完成后的数据库完整性检查没有通过")
    finally:
        target.close()
        source.close()


def create_backup(db: Session, settings, kind: str = "manual", note: str = "") -> BackupRecord:
    audios = list(db.scalars(select(AudioFile)))
    db.commit()
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    backup_id = new_id()
    set_dir = settings.backup_dir / "sets" / backup_id
    blob_dir = settings.backup_dir / "blobs"
    blob_dir.mkdir(parents=True, exist_ok=True)
    db_dest = set_dir / "storywall.db"
    _backup_sqlite(settings.db_path, db_dest)
    files = []
    for audio in audios:
        original = settings.data_dir / audio.rel_path
        if original.exists():
            digest = _sha256_file(original)
            blob = blob_dir / digest
            if not blob.exists():
                shutil.copy2(original, blob)
            files.append({"sha256": audio.sha256, "file_sha256": digest, "kind": "original", "rel_path": audio.rel_path, "size": original.stat().st_size})
            if digest != audio.sha256:
                raise AppError(500, "hash_mismatch", "录音文件和数据库里的校验值不一致，已停止备份")
        if audio.normalized_rel_path:
            normalized = settings.data_dir / audio.normalized_rel_path
            if normalized.exists():
                digest = _sha256_file(normalized)
                blob = blob_dir / digest
                if not blob.exists():
                    shutil.copy2(normalized, blob)
                files.append(
                    {
                        "sha256": audio.sha256,
                        "file_sha256": digest,
                        "kind": "normalized",
                        "rel_path": audio.normalized_rel_path,
                        "size": normalized.stat().st_size,
                    }
                )
    manifest = {"schema": 1, "created_at": now_iso(), "db_sha256": _sha256_file(db_dest), "files": files}
    (set_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    now = datetime.now(timezone.utc)
    tags = [kind]
    if kind == "daily":
        week = now.strftime("%G-W%V")
        existing = list(db.scalars(select(BackupRecord).where(BackupRecord.kind == "daily")))
        has_week = False
        for row in existing:
            if datetime.fromisoformat(row.created_at).strftime("%G-W%V") == week and "weekly" in (row.tags or []):
                has_week = True
        if not has_week:
            tags.append("weekly")
    record = BackupRecord(
        id=backup_id,
        rel_dir=f"sets/{backup_id}",
        kind=kind,
        tags=tags,
        created_at=now_iso(),
        db_sha256=manifest["db_sha256"],
        note=note[:200],
    )
    db.add(record)
    db.flush()
    return record


def prune_backups(db: Session, settings) -> int:
    rows = list(db.scalars(select(BackupRecord).order_by(BackupRecord.created_at.desc())))
    keep: set[str] = set()
    daily = [row for row in rows if "daily" in (row.tags or []) or row.kind == "daily"]
    weekly = [row for row in rows if "weekly" in (row.tags or [])]
    safety = [row for row in rows if row.kind == "safety"]
    manual = [row for row in rows if row.kind == "manual"]
    keep.update(row.id for row in daily[:14])
    keep.update(row.id for row in weekly[:8])
    keep.update(row.id for row in safety[:5])
    keep.update(row.id for row in manual)
    removed = 0
    for row in rows:
        if row.id in keep:
            continue
        set_dir = settings.backup_dir / row.rel_dir
        if set_dir.exists() and _is_inside(set_dir, settings.backup_dir):
            shutil.rmtree(set_dir)
        db.delete(row)
        removed += 1
    _gc_blobs(db, settings)
    return removed


def _gc_blobs(db: Session, settings) -> None:
    blob_dir = settings.backup_dir / "blobs"
    if not blob_dir.exists():
        return
    needed: set[str] = set()
    for row in db.scalars(select(BackupRecord)):
        manifest_path = settings.backup_dir / row.rel_dir / "manifest.json"
        if not manifest_path.exists():
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for item in manifest.get("files") or []:
            needed.add(item["file_sha256"])
    for path in blob_dir.iterdir():
        if path.is_file() and path.name not in needed and _is_inside(path, blob_dir):
            path.unlink()


def validate_backup(settings, backup_id: str) -> dict:
    set_dir = settings.backup_dir / "sets" / backup_id
    db_path = set_dir / "storywall.db"
    manifest_path = set_dir / "manifest.json"
    if not db_path.exists() or not manifest_path.exists():
        raise AppError(400, "bad_backup", "备份不完整")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if _sha256_file(db_path) != manifest.get("db_sha256"):
        raise AppError(400, "bad_backup", "备份数据库校验失败")
    connection = sqlite3.connect(db_path)
    try:
        check = connection.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise AppError(400, "bad_backup", "备份数据库完整性检查失败")
        audio_rows = connection.execute("SELECT sha256, rel_path, normalized_rel_path FROM audio_files").fetchall()
    finally:
        connection.close()
    files = {(item["sha256"], item["kind"]): item for item in manifest.get("files") or []}
    blob_dir = settings.backup_dir / "blobs"
    for sha, rel, normalized in audio_rows:
        item = files.get((sha, "original"))
        if item is None:
            raise AppError(400, "bad_backup", "备份音频清单缺少原始录音")
        blob = blob_dir / item["file_sha256"]
        if not blob.exists() or _sha256_file(blob) != item["file_sha256"]:
            raise AppError(400, "bad_backup", "备份音频内容和清单不一致")
        if normalized:
            norm = files.get((sha, "normalized"))
            if norm is None:
                raise AppError(400, "bad_backup", "备份缺少标准化音频")
            blob = blob_dir / norm["file_sha256"]
            if not blob.exists() or _sha256_file(blob) != norm["file_sha256"]:
                raise AppError(400, "bad_backup", "标准化音频校验失败")
    return manifest


def restore_backup(db: Session, settings, runtime, backup_id: str) -> dict:
    validate_backup(settings, backup_id)
    safety = create_backup(db, settings, kind="safety", note=f"恢复 {backup_id} 之前")
    db.commit()
    db.info["skip_commit"] = True
    db.close()
    set_dir = settings.backup_dir / "sets" / backup_id
    manifest = json.loads((set_dir / "manifest.json").read_text(encoding="utf-8"))
    staging = settings.data_dir / "restore-staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        shutil.copy2(set_dir / "storywall.db", staging / "storywall.db")
        blob_dir = settings.backup_dir / "blobs"
        for item in manifest.get("files") or []:
            target = staging / item["rel_path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(blob_dir / item["file_sha256"], target)
        runtime.swap_database(staging / "storywall.db", staging)
        _remember_safety(runtime, safety)
    except Exception as exc:
        runtime.swap_database(settings.backup_dir / "sets" / safety.id / "storywall.db", None)
        raise AppError(500, "restore_failed", "恢复失败，已尝试退回恢复前的数据库") from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return {"restored": backup_id, "safety_backup": safety.id}


def _remember_safety(runtime, safety: BackupRecord) -> None:
    session = runtime.factory()
    try:
        if session.get(BackupRecord, safety.id) is None:
            session.add(
                BackupRecord(
                    id=safety.id,
                    rel_dir=safety.rel_dir,
                    kind=safety.kind,
                    tags=list(safety.tags or []),
                    created_at=safety.created_at,
                    db_sha256=safety.db_sha256,
                    note=safety.note,
                )
            )
            session.commit()
    finally:
        session.close()


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False
