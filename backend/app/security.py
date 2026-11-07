from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import LoginAttempt, User, UserSession

HASHER = PasswordHasher()
SESSION_COOKIE = "storywall_session"
CSRF_HEADER = "x-csrf-token"
MAX_FAILURES = 5
LOCK_MINUTES = 15


def now_dt() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_dt().isoformat()


def new_id() -> str:
    return secrets.token_hex(16)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    return HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return HASHER.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def validate_password(password: str) -> str | None:
    if not isinstance(password, str) or len(password) < 10 or len(password) > 128:
        return "密码需要 10 到 128 个字符"
    if password.strip() != password or not password.strip():
        return "密码首尾不能是空格"
    return None


def validate_username(username: str) -> str | None:
    if not isinstance(username, str):
        return "请填写用户名"
    name = username.strip()
    if not name or len(name) > 64:
        return "用户名需要 1 到 64 个字符"
    if any(ch in name for ch in "\r\n\t"):
        return "用户名不能包含控制字符"
    return None


_DUMMY_HASH: str | None = None


def dummy_verify(password: str) -> None:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = HASHER.hash("not-a-real-credential")
    verify_password(_DUMMY_HASH, password)


def recent_failures(db: Session, ip: str) -> int:
    cutoff = (now_dt() - timedelta(minutes=LOCK_MINUTES)).isoformat()
    last_success = db.scalar(
        select(func.max(LoginAttempt.attempted_at)).where(LoginAttempt.ip == ip, LoginAttempt.success.is_(True))
    )
    stmt = select(func.count(LoginAttempt.id)).where(LoginAttempt.ip == ip, LoginAttempt.success.is_(False), LoginAttempt.attempted_at >= cutoff)
    if last_success and last_success > cutoff:
        stmt = stmt.where(LoginAttempt.attempted_at > last_success)
    return int(db.scalar(stmt) or 0)


def record_attempt(db: Session, ip: str, success: bool) -> None:
    db.add(LoginAttempt(ip=ip[:64], success=success, attempted_at=now_iso()))


def create_user(db: Session, username: str, password: str) -> User:
    name_error = validate_username(username)
    if name_error:
        raise ValueError(name_error)
    password_error = validate_password(password)
    if password_error:
        raise ValueError(password_error)
    name = username.strip()
    exists = db.scalar(select(User).where(User.username == name))
    if exists:
        raise ValueError("这个用户名已经存在")
    user = User(username=name, password_hash=hash_password(password), created_at=now_iso())
    db.add(user)
    db.flush()
    return user


def reset_password(db: Session, username: str, password: str) -> None:
    password_error = validate_password(password)
    if password_error:
        raise ValueError(password_error)
    user = db.scalar(select(User).where(User.username == username.strip()))
    if user is None:
        raise ValueError("没有这个用户")
    user.password_hash = hash_password(password)
    for sess in db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked.is_(False))):
        sess.revoked = True


def issue_session(db: Session, user: User, ip: str, user_agent: str, days: int) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    db.add(
        UserSession(
            id=new_id(),
            user_id=user.id,
            token_hash=hash_token(token),
            csrf_token=csrf,
            expires_at=(now_dt() + timedelta(days=days)).isoformat(),
            created_at=now_iso(),
            user_agent=(user_agent or "")[:300],
            ip=ip[:64],
            revoked=False,
        )
    )
    return token, csrf


def session_from_token(db: Session, token: str | None) -> UserSession | None:
    if not token:
        return None
    sess = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token), UserSession.revoked.is_(False)))
    if sess is None:
        return None
    if sess.expires_at <= now_iso():
        sess.revoked = True
        return None
    return sess
