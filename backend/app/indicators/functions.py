"""Pure indicator functions over Decimal series (no floats, no DB access).

Every output list has the same length as its input and uses `None` during warm-up.
The value at index ``i`` depends only on inputs at indices ``<= i``. That prefix
property is what makes indicators safe for bar replay: computing on bars up to a
cursor gives the same values as computing on the full series.
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from decimal import Decimal

Series = list[Decimal | None]

_ZERO = Decimal(0)
_ONE = Decimal(1)
_HUNDRED = Decimal(100)
_THREE = Decimal(3)


def _check_period(period: int) -> None:
    if period < 1:
        raise ValueError("period must be >= 1")


def sma(values: Sequence[Decimal], period: int) -> Series:
    """Simple moving average over a rolling window."""
    _check_period(period)
    out: Series = [None] * len(values)
    window = _ZERO
    for i, value in enumerate(values):
        window += value
        if i >= period:
            window -= values[i - period]
        if i >= period - 1:
            out[i] = window / period
    return out


def ema(values: Sequence[Decimal], period: int) -> Series:
    """Exponential moving average, seeded with the SMA of the first `period` values."""
    _check_period(period)
    out: Series = [None] * len(values)
    if len(values) < period:
        return out
    alpha = Decimal(2) / (period + 1)
    current = sum(values[:period], _ZERO) / period
    out[period - 1] = current
    for i in range(period, len(values)):
        current = alpha * values[i] + (_ONE - alpha) * current
        out[i] = current
    return out


def _rsi_from_averages(avg_gain: Decimal, avg_loss: Decimal) -> Decimal:
    if avg_loss == 0:
        # No losses: 100 when there were gains, neutral 50 for a flat series.
        return _HUNDRED if avg_gain > 0 else Decimal(50)
    rs = avg_gain / avg_loss
    return _HUNDRED - _HUNDRED / (_ONE + rs)


def rsi(closes: Sequence[Decimal], period: int) -> Series:
    """Wilder's RSI. The first value appears at index `period`."""
    _check_period(period)
    n = len(closes)
    out: Series = [None] * n
    if n <= period:
        return out
    changes = [closes[i] - closes[i - 1] for i in range(1, n)]
    gains = [max(c, _ZERO) for c in changes]
    losses = [max(-c, _ZERO) for c in changes]
    avg_gain = sum(gains[:period], _ZERO) / period
    avg_loss = sum(losses[:period], _ZERO) / period
    out[period] = _rsi_from_averages(avg_gain, avg_loss)
    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        out[i] = _rsi_from_averages(avg_gain, avg_loss)
    return out


def true_range(
    highs: Sequence[Decimal], lows: Sequence[Decimal], closes: Sequence[Decimal]
) -> list[Decimal]:
    """True range per bar; the first bar uses high minus low."""
    if not highs:
        return []
    tr = [highs[0] - lows[0]]
    for i in range(1, len(highs)):
        prev_close = closes[i - 1]
        tr.append(
            max(
                highs[i] - lows[i],
                abs(highs[i] - prev_close),
                abs(lows[i] - prev_close),
            )
        )
    return tr


def atr(
    highs: Sequence[Decimal],
    lows: Sequence[Decimal],
    closes: Sequence[Decimal],
    period: int,
) -> Series:
    """Wilder's average true range. The first value appears at index `period - 1`."""
    _check_period(period)
    tr = true_range(highs, lows, closes)
    n = len(tr)
    out: Series = [None] * n
    if n < period:
        return out
    current = sum(tr[:period], _ZERO) / period
    out[period - 1] = current
    for i in range(period, n):
        current = (current * (period - 1) + tr[i]) / period
        out[i] = current
    return out


def macd(
    closes: Sequence[Decimal],
    fast: int,
    slow: int,
    signal: int,
) -> dict[str, Series]:
    """MACD line (fast EMA minus slow EMA), signal EMA of that line, and histogram."""
    if not 1 <= fast < slow:
        raise ValueError("MACD requires 1 <= fast < slow")
    _check_period(signal)
    n = len(closes)
    fast_line = ema(closes, fast)
    slow_line = ema(closes, slow)
    line: Series = [
        f - s if f is not None and s is not None else None
        for f, s in zip(fast_line, slow_line, strict=False)
    ]
    first = slow - 1  # the MACD line is defined from this index onwards
    defined = [v for v in line[first:] if v is not None]
    signal_part = ema(defined, signal)
    sig: Series = [None] * n
    for j, value in enumerate(signal_part):
        sig[first + j] = value
    hist: Series = [
        m - s if m is not None and s is not None else None for m, s in zip(line, sig, strict=False)
    ]
    return {"macd": line, "signal": sig, "histogram": hist}


def vwap(
    highs: Sequence[Decimal],
    lows: Sequence[Decimal],
    closes: Sequence[Decimal],
    volumes: Sequence[Decimal],
    sessions: Sequence[Hashable],
) -> Series:
    """Volume-weighted average price on typical price, reset whenever the session key changes.

    Returns `None` while cumulative volume in the session is zero.
    """
    n = len(closes)
    out: Series = [None] * n
    cum_pv = _ZERO
    cum_v = _ZERO
    for i in range(n):
        if i == 0 or sessions[i] != sessions[i - 1]:
            cum_pv = _ZERO
            cum_v = _ZERO
        typical = (highs[i] + lows[i] + closes[i]) / _THREE
        cum_pv += typical * volumes[i]
        cum_v += volumes[i]
        out[i] = cum_pv / cum_v if cum_v > 0 else None
    return out
