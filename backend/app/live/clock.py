"""Flattrade time rule (D78, D81). Text times are IST wall clock until the real check proves
otherwise; this module is the only place that makes that assumption."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from app.core.time import IST, as_utc

# D78: text is IST wall clock. Change only here, after the real check (docs/20 section 7).
TEXT_FORMATS = ("%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d-%m-%Y %H:%M")
DAILY_RESET = time(5, 0)  # IST; the token is cut off here each day (D81)
TOKEN_LIFETIME = timedelta(hours=24)


def flattrade_to_utc(value: str | int | float | Decimal) -> datetime:
    """Text is IST wall clock (D78). Numbers are epoch seconds, absolute UTC."""
    if isinstance(value, bool):
        raise ValueError("a boolean is not a Flattrade time")
    if isinstance(value, int | float | Decimal):
        return datetime.fromtimestamp(float(value), UTC)
    text = value.strip()
    for fmt in TEXT_FORMATS:
        try:
            naive = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return IST.localize(naive).astimezone(UTC)
    raise ValueError(f"unrecognised Flattrade time: {value!r}")


def token_expiry(issued_utc: datetime) -> datetime:
    """The earlier of issue + 24 h and the next 05:00 IST after issue (D81)."""
    issued = as_utc(issued_utc)
    local = issued.astimezone(IST)
    reset = IST.localize(datetime.combine(local.date(), DAILY_RESET))
    if reset <= local:
        reset = IST.localize(datetime.combine(local.date() + timedelta(days=1), DAILY_RESET))
    return min(issued + TOKEN_LIFETIME, reset.astimezone(UTC))
