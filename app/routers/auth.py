"""Accounts: register, login, logout, forgot password, reset password."""
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.config import settings
from app.database import get_session
from app.deps import get_current_user, get_token_payload
from app.email_dev import send_reset_email
from app.models import PasswordResetToken, RevokedToken, User, utcnow
from app.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    ResetPasswordRequest,
    TokenResponse,
    UserCreate,
    UserRead,
)
from app.security import (
    DUMMY_HASH,
    create_access_token,
    hash_password,
    hash_reset_token,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["Accounts"])


@router.post("/register", response_model=UserRead, status_code=201)
def register(data: UserCreate, session: Session = Depends(get_session)):
    email = data.email.strip().lower()
    if session.exec(select(User).where(User.email == email)).first():
        raise HTTPException(409, "An account with this email already exists")

    user = User(
        email=email,
        full_name=data.full_name.strip(),
        hashed_password=hash_password(data.password),
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError:  # two people registering the same email at the same moment
        session.rollback()
        raise HTTPException(409, "An account with this email already exists")
    session.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
def login(data: LoginRequest, session: Session = Depends(get_session)):
    user = session.exec(select(User).where(User.email == data.email.strip().lower())).first()

    # Always run a bcrypt check so response time does not reveal if the email exists.
    password_ok = verify_password(data.password, user.hashed_password if user else DUMMY_HASH)
    if user is None or not password_ok or not user.is_active:
        raise HTTPException(
            401, "Incorrect email or password", headers={"WWW-Authenticate": "Bearer"}
        )

    token, expires_in = create_access_token(user)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.post("/logout", response_model=MessageResponse)
def logout(
    payload: dict = Depends(get_token_payload),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Server-side logout: the token's id (jti) goes on a revoked list.
    Every protected API checks that list, so the token stops working immediately."""
    # Housekeeping: forget revoked tokens that would have expired anyway.
    for old in session.exec(select(RevokedToken).where(RevokedToken.expires_at < utcnow())).all():
        session.delete(old)

    expires_at = datetime.fromtimestamp(payload["exp"], timezone.utc).replace(tzinfo=None)
    session.add(RevokedToken(jti=payload["jti"], expires_at=expires_at))
    session.commit()
    return MessageResponse(message="Logged out successfully")


@router.post("/forgot-password", response_model=MessageResponse)
def forgot_password(data: ForgotPasswordRequest, session: Session = Depends(get_session)):
    """Always gives the same answer, so nobody can use this to find out which emails exist."""
    user = session.exec(select(User).where(User.email == data.email.strip().lower())).first()

    if user is not None and user.is_active:
        # Only the newest reset link should work.
        older = session.exec(
            select(PasswordResetToken).where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used == False,  # noqa: E712
            )
        ).all()
        for token_row in older:
            token_row.used = True
            session.add(token_row)

        raw_token = secrets.token_urlsafe(32)
        session.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hash_reset_token(raw_token),
                expires_at=utcnow() + timedelta(minutes=settings.RESET_TOKEN_EXPIRE_MINUTES),
            )
        )
        session.commit()
        send_reset_email(user.email, raw_token)  # development simulation: prints to terminal

    return MessageResponse(message="If that email is registered, a password reset link has been sent.")


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(data: ResetPasswordRequest, session: Session = Depends(get_session)):
    token_row = session.exec(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == hash_reset_token(data.token)
        )
    ).first()
    if token_row is None or token_row.used or token_row.expires_at < utcnow():
        raise HTTPException(400, "Reset token is invalid, expired or already used")

    # Mark the token as used with a conditional UPDATE. If two requests race with the
    # same token, only one of them changes a row, so the token works exactly once.
    result = session.exec(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.id == token_row.id,
            PasswordResetToken.used == False,  # noqa: E712
        )
        .values(used=True)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        session.rollback()
        raise HTTPException(400, "Reset token is invalid, expired or already used")

    user = session.get(User, token_row.user_id)
    user.hashed_password = hash_password(data.new_password)
    user.token_version += 1  # logs the user out everywhere (old JWTs stop working)
    session.add(user)
    session.commit()
    return MessageResponse(message="Password updated. You can now log in with your new password.")
