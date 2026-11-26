"""Errors for the live feed. Messages never contain the token, the secret, or the request code."""

from __future__ import annotations

from app.core.errors import AppError


class TokenMissing(AppError):
    code = "TOKEN_MISSING"
    http_status = 409

    def __init__(self) -> None:
        super().__init__("Reconnect Flattrade: no valid session. Use Connect Flattrade to log in.")


class TokenExpired(AppError):
    code = "TOKEN_EXPIRED"
    http_status = 409

    def __init__(self) -> None:
        super().__init__("Flattrade session expired. Reconnect Flattrade to continue.")


class BrokerIPRejected(AppError):
    code = "BROKER_IP_REJECTED"
    http_status = 502


class BrokerRequestFailed(AppError):
    code = "BROKER_REQUEST_FAILED"
    http_status = 502


class EndpointNotAllowed(RuntimeError):
    """A call outside the market-data allowlist. A programming error, never a user error (D75)."""


class LiveDataGap(Exception):
    """A real premium bar is missing at `ts`. The engine skips that bar and records a
    DATA_GAP notice (D89)."""

    def __init__(self, symbol: str, ts: object) -> None:
        super().__init__(f"no real premium for {symbol} at {ts}")
        self.symbol = symbol
        self.ts = ts
