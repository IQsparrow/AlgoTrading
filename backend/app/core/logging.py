"""Structured JSON logging + correlation id (Decision D17)."""

from __future__ import annotations

import json
import logging
import sys
import uuid
from contextvars import ContextVar
from typing import cast
from urllib.parse import parse_qsl, urlencode

_correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")


def set_correlation_id(cid: str | None = None) -> str:
    cid = cid or uuid.uuid4().hex
    _correlation_id.set(cid)
    return cid


def get_correlation_id() -> str:
    return _correlation_id.get()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": get_correlation_id(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload)


SECRET_QUERY_KEYS = frozenset(
    {"code", "request_code", "token", "jkey", "access_token", "accesstoken", "api_secret"}
)


def redact_query(path: str) -> str:
    """Replace the values of secret query parameters; the rest of the path stays readable."""
    base, sep, query = path.partition("?")
    if not sep:
        return path
    pairs = parse_qsl(query, keep_blank_values=True)
    return base + "?" + urlencode(
        [(k, "REDACTED" if k.lower() in SECRET_QUERY_KEYS else v) for k, v in pairs]
    )


class SecretQueryFilter(logging.Filter):
    """Redacts the path in uvicorn access records (args: client, method, path, http, status)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            client, method, path, http_version, status = args
            record.args = (client, method, redact_query(cast(str, path)), http_version, status)
        return True


def install_access_log_redaction() -> None:
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, SecretQueryFilter) for f in access.filters):
        access.addFilter(SecretQueryFilter())


def configure_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # At DEBUG this library writes every frame: the broker sign-in with its token, and each tick.
    logging.getLogger("websockets").setLevel(max(level, logging.INFO))
    install_access_log_redaction()
