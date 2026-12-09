"""Password hashing + JWT (single-user auth, Phase 1)."""

from __future__ import annotations

import hashlib
from datetime import timedelta
from typing import cast

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import get_settings
from app.core.errors import AuthError
from app.core.time import now_utc

settings = get_settings()
_pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")


MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_BYTES = 72  # bcrypt uses at most 72 bytes


def password_problem(password: str) -> str | None:
    """Why a new password is not acceptable, or None."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"the password must be at least {MIN_PASSWORD_LENGTH} characters"
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return f"the password must be at most {MAX_PASSWORD_BYTES} bytes"
    return None


def hash_password(password: str) -> str:
    return _pwd.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _pwd.verify(password, password_hash)


ACCESS = "access"
SESSION = "session"


def password_fingerprint(password_hash: str) -> str:
    """A short digest of the stored hash: a session made before a password change no longer
    matches it, so changing the password ends every remembered sign-in."""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


def create_access_token(subject: str) -> str:
    expire = now_utc() + timedelta(minutes=settings.access_token_ttl_minutes)
    payload = {"sub": subject, "exp": expire, "typ": ACCESS}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_session_token(subject: str, password_hash: str) -> str:
    """The long-lived renewal, kept only in an httpOnly cookie. It is never a bearer token."""
    expire = now_utc() + timedelta(days=settings.session_ttl_days)
    payload = {
        "sub": subject,
        "exp": expire,
        "typ": SESSION,
        "pwh": password_fingerprint(password_hash),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def _decode(token: str) -> dict[str, object]:
    try:
        return cast(
            dict[str, object],
            jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]),
        )
    except JWTError as exc:
        raise AuthError("invalid or expired token") from exc


def decode_token(token: str) -> str:
    """The user id of a bearer token. A session (renewal) token is refused here."""
    payload = _decode(token)
    if payload.get("typ", ACCESS) != ACCESS:  # tokens from before D127 carry no type
        raise AuthError("invalid token: not an access token")
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub:
        raise AuthError("invalid token: no subject")
    return sub


def decode_session_token(token: str) -> tuple[str, str]:
    """The user id and password fingerprint of a renewal token."""
    payload = _decode(token)
    sub, pwh = payload.get("sub"), payload.get("pwh")
    if payload.get("typ") != SESSION or not isinstance(sub, str) or not isinstance(pwh, str):
        raise AuthError("invalid session")
    return sub, pwh
