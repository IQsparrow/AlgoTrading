"""User management for the server owner (D95). Members see and change only their own data."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_owner
from app.core.errors import NotFoundError, ValidationError
from app.core.security import hash_password, password_problem
from app.db.base import get_db
from app.db.models import ROLE_OWNER, User

router = APIRouter(prefix="/users", tags=["users"])
Role = Literal["owner", "member"]


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str
    role: Role = "member"


class UserUpdate(BaseModel):
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = None


def _public(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat(),
    }


def _active_owners(db: Session) -> int:
    rows = db.scalars(select(User).where(User.role == ROLE_OWNER, User.is_active.is_(True)))
    return len(list(rows))


@router.get("")
def list_users(
    owner: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    del owner
    users = db.scalars(select(User).order_by(User.created_at)).all()
    return {"items": [_public(u) for u in users]}


@router.post("", status_code=201)
def create_user(
    body: UserCreate, owner: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    del owner
    email = body.email.strip()
    if "@" not in email or " " in email:
        raise ValidationError("the email must look like name@example.com")
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise ValidationError(f"a user with the email {email} already exists")
    problem = password_problem(body.password)
    if problem:
        raise ValidationError(problem)
    user = User(email=email, password_hash=hash_password(body.password), role=body.role)
    db.add(user)
    db.commit()
    db.refresh(user)
    return _public(user)


@router.patch("/{user_id}")
def update_user(
    user_id: str,
    body: UserUpdate,
    owner: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Change a role, switch a user off or on, or set a new password. The last active owner can
    be neither demoted nor switched off, so the server always has someone in charge."""
    del owner
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError("user not found")
    loses_owner = user.role == ROLE_OWNER and user.is_active and (
        (body.role is not None and body.role != ROLE_OWNER) or body.is_active is False
    )
    if loses_owner and _active_owners(db) <= 1:
        raise ValidationError("the last active owner cannot be demoted or switched off")
    if body.password is not None:
        problem = password_problem(body.password)
        if problem:
            raise ValidationError(problem)
        user.password_hash = hash_password(body.password)
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    db.commit()
    db.refresh(user)
    if loses_owner or body.is_active is False or body.role is not None:
        from app.brokers import service as broker_connections

        broker_connections.refresh_live(db)  # a member's or inactive user's feed is dropped
    return _public(user)
