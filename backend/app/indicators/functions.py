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


def bollinger(closes: Sequence[Decimal], period: int, mult: int) -> dict[str, Series]:
    """Bollinger Bands: the SMA, and bands `mult` population standard deviations either side."""
    _check_period(period)
    n = len(closes)
    middle = sma(closes, period)
    upper: Series = [None] * n
    lower: Series = [None] * n
    for i in range(period - 1, n):
        mean = middle[i]
        assert mean is not None
        window = closes[i - period + 1 : i + 1]
        variance = sum(((v - mean) ** 2 for v in window), _ZERO) / period
        spread = variance.sqrt() * mult
        upper[i] = mean + spread
        lower[i] = mean - spread
    return {"middle": middle, "upper": upper, "lower": lower}


def stochastic(
    highs: Sequence[Decimal],
    lows: Sequence[Decimal],
    closes: Sequence[Decimal],
    period: int,
    smooth: int,
    signal: int,
) -> dict[str, Series]:
    """Stochastic oscillator. Raw %K is the close's place in the last `period` bars' range
    (50 when the range is zero); %K is its SMA over `smooth` bars and %D the SMA of %K."""
    _check_period(period)
    _check_period(smooth)
    _check_period(signal)
    n = len(closes)
    raw: Series = [None] * n
    for i in range(period - 1, n):
        top = max(highs[i - period + 1 : i + 1])
        bottom = min(lows[i - period + 1 : i + 1])
        span = top - bottom
        raw[i] = _HUNDRED * (closes[i] - bottom) / span if span > 0 else Decimal(50)
    first = period - 1
    k_part = sma([v for v in raw[first:] if v is not None], smooth)
    k: Series = [None] * n
    for j, value in enumerate(k_part):
        k[first + j] = value
    first_k = first + smooth - 1
    d_part = sma([v for v in k[first_k:] if v is not None], signal)
    d: Series = [None] * n
    for j, value in enumerate(d_part):
        d[first_k + j] = value
    return {"k": k, "d": d}


def supertrend(
    highs: Sequence[Decimal],
    lows: Sequence[Decimal],
    closes: Sequence[Decimal],
    period: int,
    mult: int,
) -> dict[str, Series]:
    """SuperTrend. `value` is the stop line (below price in an up trend, above it in a down
    trend) and `direction` is 1 for up and -1 for down. Uses Wilder's ATR."""
    _check_period(period)
    n = len(closes)
    average = atr(highs, lows, closes, period)
    line: Series = [None] * n
    direction: Series = [None] * n
    final_upper = final_lower = _ZERO
    trend = 1
    for i in range(period - 1, n):
        a = average[i]
        assert a is not None
        middle = (highs[i] + lows[i]) / 2
        upper, lower = middle + mult * a, middle - mult * a
        if i == period - 1:
            final_upper, final_lower = upper, lower
            trend = 1 if closes[i] >= middle else -1
        else:
            prev_close = closes[i - 1]
            final_upper = upper if upper < final_upper or prev_close > final_upper else final_upper
            final_lower = lower if lower > final_lower or prev_close < final_lower else final_lower
            if trend == 1 and closes[i] < final_lower:
                trend = -1
            elif trend == -1 and closes[i] > final_upper:
                trend = 1
        line[i] = final_lower if trend == 1 else final_upper
        direction[i] = Decimal(trend)
    return {"value": line, "direction": direction}
