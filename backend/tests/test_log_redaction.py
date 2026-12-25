"""The Flattrade callback carries a one-time code; uvicorn access lines must never show it."""

from __future__ import annotations

import logging

from uvicorn.logging import AccessFormatter

from app.core.logging import configure_logging, install_access_log_redaction, redact_query


def _access_line(path: str) -> str:
    """Log one record the way uvicorn does, through the real access logger and formatter."""
    install_access_log_redaction()
    logger = logging.getLogger("uvicorn.access")
    lines: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(self.format(record))

    handler = Capture()
    handler.setFormatter(AccessFormatter())
    logger.addHandler(handler)
    try:
        logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:5555", "GET", path, "1.1", 303)
    finally:
        logger.removeHandler(handler)
    assert len(lines) == 1
    return lines[0]


def test_callback_codes_never_reach_the_access_line():
    line = _access_line(
        "/api/v1/broker/flattrade/callback?request_code=ONE-TIME-AAA&code=ONE-TIME-BBB&state=ok"
    )
    assert "ONE-TIME-AAA" not in line
    assert "ONE-TIME-BBB" not in line
    assert "/api/v1/broker/flattrade/callback" in line
    assert "state=ok" in line
    assert "REDACTED" in line


def test_every_secret_key_is_redacted_case_insensitively():
    redacted = redact_query("/x?JKey=SEC1&access_token=SEC2&Token=SEC3&api_secret=SEC4&keep=1")
    for secret in ("SEC1", "SEC2", "SEC3", "SEC4"):
        assert secret not in redacted
    assert "keep=1" in redacted


def test_paths_without_a_query_are_unchanged():
    assert redact_query("/api/v1/broker/flattrade/status") == "/api/v1/broker/flattrade/status"


def test_debug_logging_never_writes_socket_frames() -> None:
    """The broker sign-in is a frame that holds the session token (and every tick is a frame)."""
    root = logging.getLogger()
    handlers, level = root.handlers, root.level
    try:
        configure_logging(logging.DEBUG)
        assert not logging.getLogger("websockets.client").isEnabledFor(logging.DEBUG)
        assert logging.getLogger("app.live.feed").isEnabledFor(logging.DEBUG)
    finally:
        root.handlers = handlers
        root.setLevel(level)
