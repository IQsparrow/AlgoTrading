"""Shared API dependencies: the signed-in user, and the owner gate for server-wide actions."""

from __future__ import annotations

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.errors import AuthError, Forbidden
from app.core.security import decode_token
from app.db.base import get_db
from app.db.models import ROLE_OWNER, User


def get_current_user(
    authorization: str = Header(default=""),
    db: Session = Depends(get_db),
) -> User:
    if not authorization.lower().startswith("bearer "):
        raise AuthError("missing bearer token")
    token = authorization.split(" ", 1)[1]
    user_id = decode_token(token)
    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise AuthError("user not found")
    return user


def require_owner(user: User = Depends(get_current_user)) -> User:
    """Server-wide actions (live feed, ingest, global kill switch, users) belong to an owner."""
    if user.role != ROLE_OWNER:
        raise Forbidden("only the server owner can do this")
    return user
