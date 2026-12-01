"""Reusable dependencies that protect private and admin APIs."""
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlmodel import Session

from app.database import get_session
from app.models import RevokedToken, User
from app.security import decode_access_token

# auto_error=False lets us return our own clear message with a 401.
bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=message,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_token_payload(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    session: Session = Depends(get_session),
) -> dict:
    """Checks the JWT signature, expiry and that it was not logged out."""
    if credentials is None:
        raise _unauthorized("Not authenticated. Log in and send 'Authorization: Bearer <token>'.")
    try:
        payload = decode_access_token(credentials.credentials)
    except JWTError:
        raise _unauthorized("Invalid or expired token")

    jti = payload.get("jti")
    if not jti or session.get(RevokedToken, jti) is not None:
        raise _unauthorized("This token has been logged out. Please log in again.")
    return payload


def get_current_user(
    payload: dict = Depends(get_token_payload),
    session: Session = Depends(get_session),
) -> User:
    try:
        user_id = int(payload.get("sub", ""))
    except (TypeError, ValueError):
        raise _unauthorized("Invalid token")

    user = session.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("User not found or disabled")
    if payload.get("ver") != user.token_version:
        raise _unauthorized("Token is no longer valid (password was changed). Please log in again.")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return user
