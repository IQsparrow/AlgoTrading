"""Shared API dependencies: current user from JWT."""

from __future__ import annotations

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.errors import AuthError
from app.core.security import decode_token
from app.db.base import get_db
from app.db.models import User


def get_current_user(
    authorization: str = Header(default=""),
    db: Session = Depends(get_db),
) -> User:
    if not authorization.lower().startswith("bearer "):
        raise AuthError("missing bearer token")
    token = authorization.split(" ", 1)[1]
    user_id = decode_token(token)
    user = db.get(User, user_id)
    if not user:
        raise AuthError("user not found")
    return user
