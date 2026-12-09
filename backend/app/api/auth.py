"""Auth routes: login, renew, sign out, me, change own password.

A sign-in has two parts (D127). The access token is short-lived and kept only in the page's memory.
The session token renews it: it lives in an httpOnly, SameSite=Strict cookie scoped to these routes,
so page scripts cannot read it and other routes never receive it. Each renewal issues a new one, a
password change ends all of them, and signing out removes this browser's."""

from __future__ import annotations

from fastapi import APIRouter, Cookie, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.errors import AuthError, ValidationError
from app.core.security import (
    create_access_token,
    create_session_token,
    decode_session_token,
    hash_password,
    password_fingerprint,
    password_problem,
    verify_password,
)
from app.db.base import get_db
from app.db.models import User

router = APIRouter(prefix="/auth", tags=["auth"])

SESSION_COOKIE = "algo_session"
COOKIE_PATH = "/api/v1/auth"


def _secure(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    return proto.split(",")[0].strip() == "https"


def _set_session(response: Response, request: Request, user: User) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        create_session_token(user.id, user.password_hash),
        max_age=get_settings().session_ttl_days * 86400,
        path=COOKIE_PATH,
        httponly=True,
        samesite="strict",
        secure=_secure(request),
    )


def _clear_session(response: Response, request: Request) -> None:
    response.delete_cookie(
        SESSION_COOKIE, path=COOKIE_PATH, httponly=True, samesite="strict", secure=_secure(request)
    )


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    id: str
    email: str
    role: str


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


@router.post("/login", response_model=TokenResponse)
def login(
    body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)
) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == body.email))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise AuthError("invalid credentials")
    _set_session(response, request, user)
    return TokenResponse(access_token=create_access_token(user.id))


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    algo_session: str | None = Cookie(default=None),
) -> TokenResponse:
    """A new access token from this browser's session cookie, and a renewed cookie. 401 when there
    is none, it expired, the user is inactive or the password changed since it was made."""
    if not algo_session:
        raise AuthError("no session")
    user_id, fingerprint = decode_session_token(algo_session)
    user = db.get(User, user_id)
    if (
        user is None
        or not user.is_active
        or password_fingerprint(user.password_hash) != fingerprint
    ):
        raise AuthError("the session has ended")
    _set_session(response, request, user)
    return TokenResponse(access_token=create_access_token(user.id))


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> None:
    """Removes this browser's session cookie; the page drops its own access token."""
    _clear_session(response, request)


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse(id=user.id, email=user.email, role=user.role)


@router.post("/password", status_code=204)
def change_password(
    body: PasswordChange,
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    if not verify_password(body.current_password, user.password_hash):
        raise AuthError("the current password is wrong")
    problem = password_problem(body.new_password)
    if problem:
        raise ValidationError(problem)
    user.password_hash = hash_password(body.new_password)
    db.commit()
    # Every other remembered sign-in ends with the old password; this browser keeps its own.
    _set_session(response, request, user)
