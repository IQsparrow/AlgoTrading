"""Encryption of broker credentials at rest (D91). Fernet (AES-128-CBC + HMAC-SHA256).

The key is CREDENTIALS_KEY from .env. In development an empty key is derived from JWT_SECRET so a
fresh clone works; production refuses to start without a real key (production guard).
"""

from __future__ import annotations

import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings
from app.core.errors import AppError


class CredentialsUnreadable(AppError):
    code = "CREDENTIALS_UNREADABLE"
    http_status = 409

    def __init__(self) -> None:
        super().__init__(
            "Saved broker credentials cannot be decrypted. CREDENTIALS_KEY has changed; "
            "enter the broker keys again."
        )


def generate_key() -> str:
    return Fernet.generate_key().decode()


def _fernet(settings: Settings) -> Fernet:
    configured = settings.credentials_key.get_secret_value().strip()
    if configured:
        try:
            return Fernet(configured.encode())
        except ValueError as exc:
            raise ValueError(
                "CREDENTIALS_KEY is not a valid key; create one with "
                "python -m scripts.generate_credentials_key"
            ) from exc
    digest = hashlib.sha256(("credentials:" + settings.jwt_secret).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(settings: Settings, values: dict[str, str]) -> str:
    payload = json.dumps(values, separators=(",", ":"), sort_keys=True).encode()
    return _fernet(settings).encrypt(payload).decode()


def decrypt(settings: Settings, token: str) -> dict[str, str]:
    if not token:
        return {}
    try:
        payload = _fernet(settings).decrypt(token.encode())
    except InvalidToken:
        raise CredentialsUnreadable() from None
    data = json.loads(payload)
    return {str(k): str(v) for k, v in data.items()}
