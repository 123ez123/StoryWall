from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Header, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.lexicon_data import FUNCTIONS, NEUTRAL, STATUSES
from app.models import AudioFile, Clip, Job, Snapshot, User, UserSession
from app.routers.deps import client_ip, current_user, db_session, remember, replay
from app.security import (
    MAX_FAILURES,
    create_user,
    dummy_verify,
    issue_session,
    now_iso,
    recent_failures,
    record_attempt,
    verify_password,
)
from app.services.audio import AudioProcessError, mime_allowed, probe_audio, sha256_bytes
from app.services.backup import create_backup, prune_backups, restore_backup, validate_backup
from app.services.exchange import export_project, export_zip, import_project_json, read_import_zip, render_story
from app.services.jobs import process_available
from app.services.seed import current_lexicon
from app.services.store import (
    add_note,
    advance_card,
    apply_emotion,
    apply_transcript_result,
    batch_update,
    bundle,
    card_brief,
    changes,
    compare_versions,
    consistency_report,
    copy_card,
    copy_version,
    create_card,
    create_group,
    create_project,
    create_snapshot,
    delete_group,
    delete_note,
    delete_orphan_files,
    edit_transcript,
    get_card,
    get_project,
    get_version,
    list_projects,
    preview_emotion,
    prune_auto_snapshots,
    purge_card,
    reorder_card,
    reset_lexicon,
    restore_card,
    restore_snapshot,
    save_layout,
    save_lexicon,
    set_hidden,
    set_version_meta,
    trash_card,
    unlock_emotion,
    update_card,
    update_project,
    _add_ref,
    _index_of,
)
from app.services.transcribe import model_status

router = APIRouter(prefix="/api")


def db_dep(request: Request):
    yield from db_session(request)


def user_dep(request: Request, db: Session = Depends(db_dep)) -> tuple[User, UserSession]:
    return current_user(request, db)


def _cookie(response: Response, request: Request, token: str) -> None:
    settings = request.app.state.settings
    secure = settings.cookie_secure == "true" or (
        settings.cookie_secure == "auto" and request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    )
    response.set_cookie(
        "storywall_session",
        token,
        httponly=True,
        samesite="lax",
        secure=secure,
        max_age=settings.session_days * 86400,
        path="/",
    )


@router.post("/auth/login")
def login(body: dict, request: Request, db: Session = Depends(db_dep)):
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    ip = client_ip(request)
    if recent_failures(db, ip) >= MAX_FAILURES:
        db.commit()
        raise AppError(429, "rate_limited", "登录失败次数过多，请 15 分钟后再试")
    user_count = db.scalar(select(func.count(User.id))) or 0
    if user_count == 0:
        dummy_verify(password)
        record_attempt(db, ip, False)
        db.commit()
        raise AppError(401, "not_initialized", "这台机器还没有账户。请在运行 StoryWall 的电脑终端里执行初始化命令。")
    user = db.scalar(select(User).where(User.username == username))
    if user is None or not verify_password(user.password_hash, password):
        if user is None:
            dummy_verify(password)
        record_attempt(db, ip, False)
        db.commit()
        raise AppError(401, "bad_credentials", "用户名或密码不正确")
    record_attempt(db, ip, True)
    token, csrf = issue_session(db, user, ip, request.headers.get("user-agent", ""), request.app.state.settings.session_days)
    response = JSONResponse({"username": user.username, "csrf_token": csrf})
    _cookie(response, request, token)
    return response


@router.post("/auth/logout")
def logout(request: Request, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    _user, sess = auth
    sess.revoked = True
    response = JSONResponse({"ok": True})
    response.delete_cookie("storywall_session", path="/")
    return response


@router.post("/auth/logout-all")
def logout_all(db: Session = Depends(db_dep), auth=Depends(user_dep)):
    user, _sess = auth
    for sess in db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked.is_(False))):
        sess.revoked = True
    response = JSONResponse({"ok": True})
    response.delete_cookie("storywall_session", path="/")
    return response


@router.get("/auth/me")
def me(auth=Depends(user_dep)):
    user, sess = auth
    return {"username": user.username, "csrf_token": sess.csrf_token}


@router.get("/health")
def health(request: Request, auth=Depends(user_dep)):
    settings = request.app.state.settings
    status = model_status(settings.model_dir)
    return {"status": "ok", "version": request.app.version, "model": status, "ffmpeg": shutil.which("ffmpeg") is not None}


@router.get("/system/disk")
def disk(request: Request, auth=Depends(user_dep)):
    settings = request.app.state.settings
    usage = shutil.disk_usage(settings.data_dir)
    return {
        "free_bytes": usage.free,
        "warn": usage.free < settings.low_disk_warn_bytes,
        "block": usage.free < settings.low_disk_block_bytes,
    }


@router.get("/system/diagnostics")
def diagnostics(request: Request, auth=Depends(user_dep)):
    import platform
    import sys

    import sherpa_onnx

    settings = request.app.state.settings
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "sherpa_onnx": getattr(sherpa_onnx, "version", ""),
        "listen_host": settings.host,
        "model": model_status(settings.model_dir),
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "data_dir_set": True,
    }


@router.get("/system/consistency")
def consistency(request: Request, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return consistency_report(db, request.app.state.settings)


@router.post("/system/orphans/delete")
def delete_orphans(body: dict, request: Request, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return delete_orphan_files(db, request.app.state.settings, bool(body.get("confirm")))


@router.get("/projects")
def projects(db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return {"projects": list_projects(db)}


@router.post("/projects")
def project_create(body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep), x_command_id: str | None = Header(default=None)):
    hit = replay(db, x_command_id)
    if hit:
        return hit
    created = create_project(db, body.get("name") or "", body.get("description") or "", body.get("id"))
    remember(db, x_command_id, created)
    return created


@router.patch("/projects/{project_id}")
def project_patch(project_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return update_project(db, project_id, int(body["revision"]), body.get("name"), body.get("description"))


@router.get("/projects/{project_id}/bundle")
def project_bundle(project_id: str, request: Request, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return bundle(db, project_id, request.app.state.settings)


@router.get("/projects/{project_id}/changes")
def project_changes(project_id: str, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return changes(db, project_id)


@router.post("/projects/{project_id}/versions")
def version_create(project_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep), x_command_id: str | None = Header(default=None)):
    hit = replay(db, x_command_id)
    if hit:
        return hit
    version = copy_version(db, project_id, body["source_version_id"], body.get("name") or "B 版", body.get("description") or "")
    payload = {"id": version.id, "name": version.name, "order_revision": version.order_revision, "layout_revision": version.layout_revision}
    remember(db, x_command_id, payload)
    return payload


@router.patch("/versions/{version_id}")
def version_patch(version_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    version = set_version_meta(db, version_id, body.get("name"), body.get("description"), body.get("locked"))
    return {"id": version.id, "name": version.name, "locked": version.locked, "description": version.description}


@router.post("/versions/{version_id}/cards")
def card_create(version_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep), x_command_id: str | None = Header(default=None)):
    hit = replay(db, x_command_id)
    if hit:
        return hit
    card = create_card(db, version_id, body.get("after_card_id"), body.get("id"), body.get("order_revision"))
    payload = card_brief(db, card, _index_of(db, card))
    remember(db, x_command_id, payload)
    return payload


@router.post("/versions/{version_id}/advance")
def card_advance(version_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep), x_command_id: str | None = Header(default=None)):
    hit = replay(db, x_command_id)
    if hit:
        return hit
    card = advance_card(db, version_id, body["from_card_id"], int(body["order_revision"]))
    payload = card_brief(db, card, _index_of(db, card))
    remember(db, x_command_id, payload)
    return payload


@router.post("/versions/{version_id}/reorder")
def card_reorder(version_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    reorder_card(db, version_id, body["card_id"], body.get("after_card_id"), int(body["order_revision"]))
    version = get_version(db, version_id)
    return {"order_revision": version.order_revision}


@router.post("/versions/{version_id}/layout")
def layout_save(version_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    revision = save_layout(db, version_id, int(body["layout_revision"]), body.get("items") or [], body.get("groups"))
    return {"layout_revision": revision}


@router.post("/versions/{version_id}/batch")
def batch(version_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return batch_update(db, version_id, body)


@router.post("/versions/{version_id}/groups")
def group_create(version_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    group = create_group(
        db,
        version_id,
        body.get("name") or "分组",
        float(body.get("x") or 40),
        float(body.get("y") or 40),
        float(body.get("w") or 680),
        float(body.get("h") or 460),
        int(body["layout_revision"]),
    )
    version = get_version(db, version_id)
    return {
        "id": group.id,
        "name": group.name,
        "x": group.x,
        "y": group.y,
        "w": group.w,
        "h": group.h,
        "revision": group.revision,
        "layout_revision": version.layout_revision,
    }


@router.delete("/groups/{group_id}")
def group_delete(group_id: str, layout_revision: int, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    from app.models import CardGroup

    existing = db.get(CardGroup, group_id)
    version_id = existing.version_id if existing else ""
    delete_group(db, group_id, layout_revision)
    version = get_version(db, version_id)
    return {"ok": True, "layout_revision": version.layout_revision}


@router.patch("/cards/{card_id}")
def card_patch(card_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    card = update_card(db, card_id, int(body["revision"]), body.get("fields") or body)
    return card_brief(db, card, _index_of(db, card))


@router.post("/cards/{card_id}/hide")
def card_hide(card_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    card = set_hidden(db, card_id, int(body["revision"]), True)
    return card_brief(db, card, _index_of(db, card))


@router.post("/cards/{card_id}/unhide")
def card_unhide(card_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    card = set_hidden(db, card_id, int(body["revision"]), False)
    return card_brief(db, card, _index_of(db, card))


@router.post("/cards/{card_id}/trash")
def card_trash(card_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    card = trash_card(db, card_id, int(body["revision"]), int(body["order_revision"]))
    payload = card_brief(db, card, _index_of(db, card))
    payload["order_revision"] = get_version(db, card.version_id).order_revision
    return payload


@router.post("/cards/{card_id}/restore")
def card_restore(card_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    card = restore_card(db, card_id, int(body["order_revision"]))
    payload = card_brief(db, card, _index_of(db, card))
    payload["order_revision"] = get_version(db, card.version_id).order_revision
    return payload


@router.post("/cards/{card_id}/purge")
def card_purge(card_id: str, body: dict, request: Request, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return purge_card(db, card_id, bool(body.get("confirm")), request.app.state.settings)


@router.post("/cards/{card_id}/copy")
def card_copy(card_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    card = copy_card(db, card_id, int(body["order_revision"]))
    payload = card_brief(db, card, _index_of(db, card))
    payload["order_revision"] = get_version(db, card.version_id).order_revision
    return payload


@router.put("/cards/{card_id}/transcripts/{transcript_id}")
def transcript_put(card_id: str, transcript_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    card = edit_transcript(db, card_id, transcript_id, int(body["revision"]), body.get("text") or "")
    return card_brief(db, card, _index_of(db, card))


@router.post("/cards/{card_id}/notes")
def note_create(card_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    note = add_note(db, card_id, int(body["revision"]), body.get("text") or "", body.get("source") or "typed", body.get("clip_id"))
    card = get_card(db, card_id)
    return {"id": note.id, "text": note.text, "source": note.source, "created_at": note.created_at, "card_revision": card.revision}


@router.delete("/notes/{note_id}")
def note_delete(note_id: str, revision: int, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    card = delete_note(db, note_id, revision)
    return {"ok": True, "card_id": card.id, "card_revision": card.revision}


@router.post("/cards/{card_id}/emotion/unlock")
def emotion_unlock(card_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    card = unlock_emotion(db, card_id, int(body["revision"]))
    return card_brief(db, card, _index_of(db, card))


@router.get("/lexicon")
def lexicon_get(db: Session = Depends(db_dep), auth=Depends(user_dep)):
    lexicon_id, emotions, negations = current_lexicon(db)
    return {
        "version": lexicon_id,
        "negations": negations,
        "neutral": NEUTRAL,
        "emotions": [
            {
                "key": item.key,
                "name": item.name,
                "priority": item.priority,
                "order": item.sort_order,
                "color_light": item.color_light,
                "color_dark": item.color_dark,
                "keywords": item.keywords,
            }
            for item in emotions
        ],
        "labels": {"functions": FUNCTIONS, "statuses": STATUSES},
    }


@router.put("/lexicon")
def lexicon_put(body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    version = save_lexicon(db, body.get("emotions") or [], body.get("negations") or [], body.get("note") or "")
    return {"version": version}


@router.post("/lexicon/reset")
def lexicon_reset(db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return {"version": reset_lexicon(db)}


@router.post("/versions/{version_id}/emotion/preview")
def emotion_preview(version_id: str, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return preview_emotion(db, version_id)


@router.post("/versions/{version_id}/emotion/apply")
def emotion_apply(version_id: str, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return apply_emotion(db, version_id)


@router.post("/versions/{version_id}/snapshots")
def snapshot_create(version_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    snap = create_snapshot(db, version_id, "manual", body.get("note") or "")
    return {"id": snap.id, "name": snap.name, "created_at": snap.created_at}


@router.get("/projects/{project_id}/snapshots")
def snapshot_list(project_id: str, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    get_project(db, project_id)
    rows = db.scalars(select(Snapshot).where(Snapshot.project_id == project_id).order_by(Snapshot.created_at.desc()))
    return {
        "snapshots": [
            {"id": row.id, "version_id": row.version_id, "name": row.name, "note": row.note, "kind": row.kind, "created_at": row.created_at}
            for row in rows
        ]
    }


@router.post("/snapshots/{snapshot_id}/restore")
def snapshot_restore(snapshot_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    version = restore_snapshot(db, snapshot_id, body.get("name"))
    return {"id": version.id, "name": version.name}


@router.post("/maintenance/prune-snapshots")
def snapshots_prune(request: Request, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return {"removed": prune_auto_snapshots(db, request.app.state.settings)}


@router.get("/versions/compare")
def versions_compare(left: str, right: str, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return compare_versions(db, left, right)


@router.post("/clips/upload")
async def clip_upload(
    request: Request,
    clip_id: str = Form(),
    card_id: str = Form(),
    version_id: str = Form(),
    mode: str = Form(),
    base_revision: int = Form(),
    sha256: str = Form(),
    mime: str = Form(),
    file: UploadFile = File(),
    db: Session = Depends(db_dep),
    auth=Depends(user_dep),
):
    settings = request.app.state.settings
    data = await file.read(settings.upload_max_bytes + 1)
    if len(data) > settings.upload_max_bytes:
        raise AppError(413, "too_large", "单段录音不能超过 25MB")
    if sha256_bytes(data) != sha256.lower():
        raise AppError(400, "bad_hash", "录音校验不一致，本地分片仍保留在这台浏览器里")
    existing = db.get(Clip, clip_id)
    if existing is not None:
        if existing.sha256 != sha256.lower():
            raise AppError(409, "clip_conflict", "同一段录音已经有不同的内容")
        job = db.scalar(select(Job).where(Job.clip_id == clip_id))
        return {"clip_id": clip_id, "job_id": job.id if job else None, "status": job.status if job else "confirmed", "idempotent": True}
    card = get_card(db, card_id)
    version = get_version(db, version_id)
    if card.version_id != version.id:
        raise AppError(400, "binding", "卡片和结构版本对不上，这段录音没有入库")
    if mode not in {"append", "replace", "note"}:
        raise AppError(400, "bad_mode", "录音模式只能是追加、替换或备注")
    if not mime_allowed(mime):
        raise AppError(400, "bad_mime", "这个音频格式不在允许范围内")
    usage = shutil.disk_usage(settings.data_dir)
    if usage.free < settings.low_disk_block_bytes:
        raise AppError(507, "low_disk", "磁盘剩余空间低于 2GB，已拒绝新录音。本地分片仍保留。")
    incoming = settings.audio_dir / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    temp = incoming / clip_id
    temp.write_bytes(data)
    try:
        probed = probe_audio(temp)
    except AudioProcessError as exc:
        temp.unlink(missing_ok=True)
        raise AppError(400, exc.code, exc.message) from exc
    duration = probed.get("duration_sec")
    if duration is not None and duration > settings.clip_max_seconds:
        temp.unlink(missing_ok=True)
        raise AppError(400, "too_long", "单段录音最长 3 分钟")
    ext = {
        "audio/webm": ".webm",
        "video/webm": ".webm",
        "audio/mp4": ".mp4",
        "audio/m4a": ".m4a",
        "audio/x-m4a": ".m4a",
        "audio/wav": ".wav",
        "audio/wave": ".wav",
        "audio/x-wav": ".wav",
        "audio/mpeg": ".mp3",
        "audio/ogg": ".ogg",
    }.get(mime.split(";")[0].strip().lower(), ".bin")
    rel = f"audio/{sha256.lower()[:2]}/{sha256.lower()}{ext}"
    final = settings.data_dir / rel
    final.parent.mkdir(parents=True, exist_ok=True)
    if not final.exists():
        temp.replace(final)
    else:
        temp.unlink(missing_ok=True)
    audio = db.scalar(select(AudioFile).where(AudioFile.sha256 == sha256.lower()))
    if audio is None:
        audio = AudioFile(
            id=__import__("app.security", fromlist=["new_id"]).new_id(),
            sha256=sha256.lower(),
            rel_path=rel,
            mime=mime.split(";")[0].strip().lower(),
            size_bytes=len(data),
            duration_sec=duration,
            created_at=now_iso(),
        )
        db.add(audio)
        db.flush()
    clip = Clip(
        id=clip_id,
        audio_id=audio.id,
        card_id=card.id,
        version_id=version.id,
        project_id=version.project_id,
        mode=mode,
        base_revision=base_revision,
        sha256=sha256.lower(),
        mime=audio.mime,
        size_bytes=len(data),
        duration_sec=duration,
        state="active",
        created_at=now_iso(),
    )
    db.add(clip)
    from app.security import new_id

    job = Job(
        id=new_id(),
        clip_id=clip.id,
        card_id=card.id,
        version_id=version.id,
        project_id=version.project_id,
        mode=mode,
        base_revision=base_revision,
        status="queued",
        result_meta={},
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    db.add(job)
    _add_ref(db, audio.id, "clip", clip.id)
    db.flush()
    return {"clip_id": clip.id, "job_id": job.id, "status": job.status, "idempotent": False}


@router.get("/clips/{clip_id}/media")
def clip_media(clip_id: str, request: Request, kind: str = "original", db: Session = Depends(db_dep), auth=Depends(user_dep)):
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise AppError(404, "not_found", "没有这段录音")
    audio = db.get(AudioFile, clip.audio_id)
    rel = audio.normalized_rel_path if kind == "normalized" and audio.normalized_rel_path else audio.rel_path
    path = (request.app.state.settings.data_dir / rel).resolve()
    root = request.app.state.settings.audio_dir.resolve()
    if root not in path.parents or not path.is_file():
        raise AppError(404, "missing_file", "录音文件不在数据目录里")
    return FileResponse(path, media_type=audio.mime or "application/octet-stream", filename=path.name)


@router.get("/jobs")
def job_list(project_id: str, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    rows = db.scalars(select(Job).where(Job.project_id == project_id).order_by(Job.created_at))
    return {
        "jobs": [
            {
                "id": job.id,
                "clip_id": job.clip_id,
                "card_id": job.card_id,
                "version_id": job.version_id,
                "mode": job.mode,
                "status": job.status,
                "error_code": job.error_code,
                "error_message": job.error_message,
                "result_text": job.result_text if job.status == "needs_decision" else None,
            }
            for job in rows
        ]
    }


@router.post("/jobs/{job_id}/retry")
def job_retry(job_id: str, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(404, "not_found", "没有这个识别任务")
    if job.status not in {"failed", "needs_decision"}:
        raise AppError(400, "bad_state", "只有失败的任务可以重试")
    job.status = "queued"
    job.error_code = ""
    job.error_message = ""
    job.result_text = None
    job.updated_at = now_iso()
    return {"id": job.id, "status": job.status}


@router.post("/jobs/{job_id}/decide")
def job_decide(job_id: str, body: dict, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    job = db.get(Job, job_id)
    if job is None or job.status != "needs_decision":
        raise AppError(400, "bad_state", "没有待决定的识别结果")
    action = body.get("action")
    if action == "discard":
        job.status = "discarded"
        job.updated_at = now_iso()
        return {"id": job.id, "status": job.status}
    if action not in {"append", "replace"}:
        raise AppError(400, "bad_action", "请选择追加或替换")
    apply_transcript_result(db, job, job.result_text or "", job.result_meta or {}, force="note" if job.mode == "note" and action == "append" else action)
    return {"id": job.id, "status": job.status}


@router.post("/jobs/pump")
def job_pump(request: Request, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    """Run queued local jobs. The request transaction is committed first so SQLite can take the write lock."""
    db.commit()
    settings = request.app.state.settings
    count = process_available(request.app.state.runtime.factory, settings, limit=20)
    return {"processed": count}


@router.get("/projects/{project_id}/export")
def project_export(project_id: str, version_id: str, kind: str = "json", db: Session = Depends(db_dep), auth=Depends(user_dep)):
    if kind == "json":
        return export_project(db, project_id, version_id)
    if kind not in {"md", "txt", "csv"}:
        raise AppError(400, "bad_format", "导出格式只能是 json、md、txt 或 csv")
    text, mime, _filename = render_story(db, project_id, version_id, kind)
    return Response(content=text.encode("utf-8-sig" if kind == "csv" else "utf-8"), media_type=mime)


@router.get("/projects/{project_id}/export.zip")
def project_export_zip(project_id: str, request: Request, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    data = export_zip(db, request.app.state.settings, project_id)
    return Response(content=data, media_type="application/zip", headers={"Content-Disposition": "attachment; filename=storywall-project.zip"})


@router.post("/import")
async def import_bundle(request: Request, file: UploadFile = File(), db: Session = Depends(db_dep), auth=Depends(user_dep)):
    settings = request.app.state.settings
    raw = await file.read(settings.import_max_bytes + 1)
    if len(raw) > settings.import_max_bytes:
        raise AppError(400, "too_large", "导入文件超过上限")
    name = (file.filename or "").lower()
    if name.endswith(".zip") or raw[:2] == b"PK":
        payload, audio = read_import_zip(raw, settings)
    else:
        import json

        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AppError(400, "bad_json", "无法解析导入文件") from exc
        audio = {}
    create_backup(db, settings, kind="safety", note="导入前")
    project = import_project_json(db, settings, payload, audio)
    return {"project_id": project.id, "name": project.name}


@router.post("/backups")
def backup_create(body: dict, request: Request, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    record = create_backup(db, request.app.state.settings, kind=body.get("kind") or "manual", note=body.get("note") or "")
    prune_backups(db, request.app.state.settings)
    return {"id": record.id, "kind": record.kind, "tags": record.tags, "created_at": record.created_at}


@router.get("/backups")
def backup_list(db: Session = Depends(db_dep), auth=Depends(user_dep)):
    from app.models import BackupRecord

    rows = db.scalars(select(BackupRecord).order_by(BackupRecord.created_at.desc()))
    return {"backups": [{"id": row.id, "kind": row.kind, "tags": row.tags, "created_at": row.created_at, "note": row.note} for row in rows]}


@router.post("/backups/{backup_id}/validate")
def backup_validate(backup_id: str, request: Request, auth=Depends(user_dep)):
    validate_backup(request.app.state.settings, backup_id)
    return {"ok": True}


@router.post("/backups/{backup_id}/restore")
def backup_restore(backup_id: str, request: Request, db: Session = Depends(db_dep), auth=Depends(user_dep)):
    return restore_backup(db, request.app.state.settings, request.app.state.runtime, backup_id)
