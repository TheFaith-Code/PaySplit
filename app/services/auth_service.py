from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_token, hash_password, hash_token, new_secret_token, token_expiry
from app.models import AuthSession, PasswordResetToken, User
from app.services import audit
from app.services.email import send_email


def _aware(value: datetime) -> datetime:
    # SQLite returns naive datetimes even for timezone=True columns.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def create_session(db: Session, user: User, user_agent: str = "", ip: str = "") -> str:
    session = AuthSession(
        user_id=user.id,
        token_hash="",  # filled after the token is signed
        user_agent=(user_agent or "")[:255],
        ip=(ip or "")[:45],
        expires_at=token_expiry(),
    )
    db.add(session)
    db.flush()
    token = create_token(user.id, session.id)
    session.token_hash = hash_token(token)
    db.flush()
    return token


def revoke_session(db: Session, session: AuthSession) -> None:
    if not session.revoked_at:
        session.revoked_at = datetime.now(timezone.utc)


def revoke_all_sessions(db: Session, user_id: str, except_id: str | None = None) -> None:
    rows = db.scalars(select(AuthSession).where(AuthSession.user_id == user_id,
                                                AuthSession.revoked_at.is_(None))).all()
    now = datetime.now(timezone.utc)
    for row in rows:
        if row.id != except_id:
            row.revoked_at = now


def get_active_session(db: Session, session_id: str, token: str, user_id: str) -> AuthSession | None:
    row = db.get(AuthSession, session_id)
    if not row or row.user_id != user_id or row.revoked_at is not None:
        return None
    if row.token_hash != hash_token(token) or _aware(row.expires_at) <= datetime.now(timezone.utc):
        return None
    return row


def create_password_reset(db: Session, user: User) -> str:
    token = new_secret_token()
    minutes = settings.password_reset_minutes
    expires = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=minutes)
    row = PasswordResetToken(user_id=user.id, token_hash=hash_token(token), expires_at=expires)
    db.add(row)
    db.flush()
    audit.log_event(db, user.id, "auth.password_reset_requested")
    link = f"{settings.app_base_url.rstrip('/')}/reset-password?token={token}"
    send_email(
        user.email,
        "Reset your PaySplit password",
        f"Use this link within {minutes} minutes to set a new password:\n\n{link}\n\n"
        "If you did not ask for this, ignore the message. Your password has not changed.\n",
    )
    return token


def redeem_password_reset(db: Session, token: str, new_password: str) -> User:
    row = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(token)))
    if not row or row.used_at is not None or _aware(row.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(400, "Reset link is invalid or has expired")
    user = db.get(User, row.user_id)
    if not user:
        raise HTTPException(400, "Reset link is invalid or has expired")
    user.password_hash = hash_password(new_password)
    row.used_at = datetime.now(timezone.utc)
    revoke_all_sessions(db, user.id)
    audit.log_event(db, user.id, "auth.password_reset_completed")
    db.flush()
    return user
