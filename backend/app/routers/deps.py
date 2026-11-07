from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import CommandLog, User, UserSession
from app.security import session_from_token
from app.services.store import unlink_pending


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else ""
    if peer in {"127.0.0.1", "::1", "localhost", "testclient"}:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64] or peer
    return (peer or "unknown")[:64]


def db_session(request: Request):
    runtime = request.app.state.runtime
    if not runtime.accepting:
        raise AppError(503, "restoring", "正在恢复备份，请稍后再试")
    db = runtime.factory()
    try:
        yield db
        if db.info.get("skip_commit"):
            return
        pending = list(db.info.get("pending_unlinks") or [])
        db.commit()
        db.info["pending_unlinks"] = pending
        unlink_pending(db)
    except Exception:
        if db.is_active:
            db.rollback()
        raise
    finally:
        db.close()


def current_user(request: Request, db: Session) -> tuple[User, UserSession]:
    token = request.cookies.get("storywall_session")
    sess = session_from_token(db, token)
    if sess is None:
        raise AppError(401, "unauthorized", "未登录")
    user = db.get(User, sess.user_id)
    if user is None:
        raise AppError(401, "unauthorized", "未登录")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        csrf = request.headers.get("x-csrf-token")
        if not csrf or csrf != sess.csrf_token:
            raise AppError(403, "csrf", "缺少或无效的 CSRF 令牌")
    return user, sess


def replay(db: Session, command_id: str | None):
    if not command_id:
        return None
    row = db.get(CommandLog, command_id[:80])
    if row is None:
        return None
    return JSONResponse(row.response)


def remember(db: Session, command_id: str | None, payload: dict) -> None:
    if not command_id:
        return
    key = command_id[:80]
    if db.get(CommandLog, key) is None:
        from app.security import now_iso

        db.add(CommandLog(id=key, status_code=200, response=payload, created_at=now_iso()))
