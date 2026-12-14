from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, auth_context, current_user
from app.core.config import settings
from app.core.ratelimit import auth_rate_limit
from app.core.security import hash_password, verify_password
from app.db.session import get_db
from app.models import AuthSession, User
from app.schemas import (
    ChangePasswordIn,
    LoginIn,
    PasswordResetConfirmIn,
    PasswordResetRequestIn,
    PasswordResetRequestOut,
    SessionOut,
    SignupIn,
    TokenOut,
)
from app.services import audit, auth_service, notifications

router = APIRouter(prefix="/auth", tags=["auth"])


def _client(request: Request) -> tuple[str, str]:
    return request.headers.get("user-agent", ""), (request.client.host if request.client else "")


def _token_out(token: str) -> TokenOut:
    return TokenOut(access_token=token, expires_in=settings.jwt_expire_minutes * 60)


@router.post("/signup", response_model=TokenOut, status_code=201)
def signup(body: SignupIn, request: Request, db: Session = Depends(get_db), _: None = Depends(auth_rate_limit)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Email already registered")
    user = User(email=email, password_hash=hash_password(body.password), full_name=body.full_name)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:  # concurrent signup with the same email
        db.rollback()
        raise HTTPException(409, "Email already registered")
    agent, ip = _client(request)
    token = auth_service.create_session(db, user, agent, ip)
    audit.log_event(db, user.id, "auth.signup", ip=ip)
    notifications.notify(db, user, "welcome", "Welcome to PaySplit",
                         "Complete identity verification to start your first split.", email=True)
    db.commit()
    return _token_out(token)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db), _: None = Depends(auth_rate_limit)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    agent, ip = _client(request)
    if not user or not verify_password(body.password, user.password_hash):
        audit.log_event(db, user.id if user else None, "auth.login_failed", ip=ip)
        db.commit()
        raise HTTPException(401, "Invalid credentials")
    token = auth_service.create_session(db, user, agent, ip)
    audit.log_event(db, user.id, "auth.login", ip=ip)
    db.commit()
    return _token_out(token)


@router.post("/logout", status_code=204)
def logout(ctx: AuthContext = Depends(auth_context), db: Session = Depends(get_db)):
    auth_service.revoke_session(db, ctx.session)
    audit.log_event(db, ctx.user.id, "auth.logout")
    db.commit()
    return Response(status_code=204)


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(AuthSession).where(AuthSession.user_id == user.id)
                      .order_by(AuthSession.created_at.desc())).all()


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_session(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.get(AuthSession, session_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "Session not found")
    auth_service.revoke_session(db, row)
    audit.log_event(db, user.id, "auth.session_revoked", session_id=session_id)
    db.commit()
    return Response(status_code=204)


@router.post("/password-reset/request", response_model=PasswordResetRequestOut)
def request_password_reset(body: PasswordResetRequestIn, db: Session = Depends(get_db),
                           _: None = Depends(auth_rate_limit)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    dev_token = None
    if user:
        dev_token = auth_service.create_password_reset(db, user)
        db.commit()
    # Same response for unknown emails, so the endpoint cannot be used to find users.
    if settings.environment == "production":
        dev_token = None
    return PasswordResetRequestOut(message="If that email exists, a reset link has been sent.", dev_token=dev_token)


@router.post("/password-reset/confirm", response_model=TokenOut)
def confirm_password_reset(body: PasswordResetConfirmIn, request: Request, db: Session = Depends(get_db),
                           _: None = Depends(auth_rate_limit)):
    user = auth_service.redeem_password_reset(db, body.token, body.new_password)
    agent, ip = _client(request)
    token = auth_service.create_session(db, user, agent, ip)
    notifications.notify(db, user, "security", "Password changed",
                         "Your PaySplit password was reset. All old sessions were signed out.", email=True)
    db.commit()
    return _token_out(token)


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordIn, ctx: AuthContext = Depends(auth_context),
                    db: Session = Depends(get_db)):
    if not verify_password(body.current_password, ctx.user.password_hash):
        raise HTTPException(401, "Current password is not correct")
    ctx.user.password_hash = hash_password(body.new_password)
    auth_service.revoke_all_sessions(db, ctx.user.id, except_id=ctx.session.id)
    audit.log_event(db, ctx.user.id, "auth.password_changed")
    notifications.notify(db, ctx.user, "security", "Password changed",
                         "Your PaySplit password was changed. Other sessions were signed out.", email=True)
    db.commit()
    return Response(status_code=204)
