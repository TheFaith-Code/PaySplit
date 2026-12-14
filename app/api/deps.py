from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import decode_token
from app.db.session import get_db
from app.models import AuthSession, User
from app.services import auth_service

bearer = HTTPBearer()


@dataclass
class AuthContext:
    user: User
    session: AuthSession


def auth_context(creds: HTTPAuthorizationCredentials = Depends(bearer),
                 db: Session = Depends(get_db)) -> AuthContext:
    try:
        payload = decode_token(creds.credentials)
        user_id, session_id = payload["sub"], payload["sid"]
    except (jwt.PyJWTError, KeyError):
        raise HTTPException(401, "Invalid or expired token")
    user = db.get(User, user_id)
    session = auth_service.get_active_session(db, session_id, creds.credentials, user_id) if user else None
    if not user or not session:
        # Revoked sessions and old tokens without a session id land here.
        raise HTTPException(401, "Session is invalid or has expired")
    return AuthContext(user=user, session=session)


def current_user(ctx: AuthContext = Depends(auth_context)) -> User:
    return ctx.user


def current_session(ctx: AuthContext = Depends(auth_context)) -> AuthSession:
    return ctx.session


def verified_user(user: User = Depends(current_user)) -> User:
    if user.kyc_status != "verified" or user.kyc_tier < 1:
        raise HTTPException(403, "KYC verification required")
    return user
