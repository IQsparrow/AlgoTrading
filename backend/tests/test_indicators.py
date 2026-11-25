"""Unit tests for indicator math: reference values, Decimal-only outputs, prefix invariance."""

from __future__ import annotations

import random
from decimal import Decimal

import pytest

from app.indicators import functions as fn
from app.indicators.registry import DEFAULTS, OhlcvSeries, compute, normalize_params

D = Decimal


def dec(values: list[int | float | str]) -> list[Decimal]:
    return [D(str(v)) for v in values]


def approx_equal(actual: list, expected: list, tol: str = "1e-9") -> None:
    assert len(actual) == len(expected)
    for a, e in zip(actual, expected, strict=False):
        if e is None:
            assert a is None
        else:
            assert a is not None
            assert abs(a - D(str(e))) < D(tol), f"{a} != {e}"


def test_sma_reference_values():
    out = fn.sma(dec([1, 2, 3, 10, 5]), 3)
    approx_equal(out, [None, None, 2, 5, 6])


def test_ema_reference_values():
    # Seed = SMA(1,2,3) = 2; alpha = 0.5 -> 6, then 5.5
    out = fn.ema(dec([1, 2, 3, 10, 5]), 3)
    approx_equal(out, [None, None, 2, 6, 5.5])


def test_ema_short_series_is_all_warmup():
    assert fn.ema(dec([1, 2]), 3) == [None, None]


def test_rsi_mixed_moves_match_wilder():
    # changes +1,-1,+1,-1 with period 2 -> 50, 75, 37.5
    out = fn.rsi(dec([10, 11, 10, 11, 10]), 2)
    approx_equal(out, [None, None, 50, 75, 37.5])


def test_rsi_all_gains_is_100_and_flat_is_50():
    approx_equal(fn.rsi(dec([1, 2, 3, 4, 5]), 2), [None, None, 100, 100, 100])
    approx_equal(fn.rsi(dec([5, 5, 5, 5, 5]), 2), [None, None, 50, 50, 50])


def test_atr_constant_range():
    highs = dec([12, 12, 12, 12])
    lows = dec([10, 10, 10, 10])
    closes = dec([11, 11, 11, 11])
    approx_equal(fn.atr(highs, lows, closes, 2), [None, 2, 2, 2])


def test_true_range_uses_previous_close_for_gaps():
    # Bar 2 gaps up: |high - prev close| = 9 dominates high - low = 1.
    tr = fn.true_range(dec([11, 20]), dec([10, 19]), dec([10.5, 19.5]))
    assert tr[0] == D("1")
    assert tr[1] == D("9.5")  # max(1, |20-10.5|=9.5, |19-10.5|=8.5)


def test_macd_is_difference_of_emas_and_histogram_is_line_minus_signal():
    rng = random.Random(3)
    closes = [D(100) + D(rng.randint(-500, 500)) / 100 for _ in range(60)]
    out = fn.macd(closes, 3, 6, 4)
    fast = fn.ema(closes, 3)
    slow = fn.ema(closes, 6)
    for i in range(60):
        if slow[i] is None:
            assert out["macd"][i] is None
        else:
            assert out["macd"][i] == fast[i] - slow[i]
    assert out["signal"][:5] == [None] * 5  # line defined from index 5, signal from index 8
    assert out["signal"][8] is not None
    for m, s, h in zip(out["macd"], out["signal"], out["histogram"], strict=False):
        if m is not None and s is not None:
            assert h == m - s
        else:
            assert h is None


def test_macd_constant_series_gives_zero_histogram():
    closes = dec([7] * 20)
    out = fn.macd(closes, 2, 4, 2)
    assert out["macd"][3] == 0
    assert out["histogram"][-1] == 0


def test_macd_rejects_fast_not_below_slow():
    with pytest.raises(ValueError):
        fn.macd(dec([1, 2, 3]), 5, 5, 2)


def test_vwap_resets_per_session_and_skips_zero_volume():
    prices = dec([10, 20, 30])
    volumes = dec([1, 3, 2])
    sessions = ["d1", "d1", "d2"]
    out = fn.vwap(prices, prices, prices, volumes, sessions)
    approx_equal(out, [10, 17.5, 30])
    assert fn.vwap(dec([10]), dec([10]), dec([10]), dec([0]), ["d1"]) == [None]


def test_sma_period_longer_than_series_is_all_none():
    assert fn.sma(dec([1, 2]), 5) == [None, None]


def test_invalid_period_rejected():
    with pytest.raises(ValueError):
        fn.ema(dec([1, 2, 3]), 0)


def test_outputs_are_decimal_never_float():
    closes = dec([1, 2, 3, 4, 5, 6, 7, 8])
    data = OhlcvSeries(high=closes, low=closes, close=closes, volume=closes, sessions=[0] * 8)
    small = {
        "EMA": {"period": 3},
        "SMA": {"period": 3},
        "RSI": {"period": 3},
        "ATR": {"period": 3},
        "MACD": {"fast": 2, "slow": 4, "signal": 2},
        "VWAP": {},
    }
    assert set(small) == set(DEFAULTS)
    for name, supplied in small.items():
        params = normalize_params(name, supplied)
        for column in compute(name, params, data).values():
            for value in column:
                assert value is None or isinstance(value, Decimal)


def _random_bars(n: int, seed: int) -> OhlcvSeries:
    rng = random.Random(seed)
    close = [D(100) + D(rng.randint(-300, 300)) / 100 for _ in range(n)]
    high = [c + D(rng.randint(0, 50)) / 100 for c in close]
    low = [c - D(rng.randint(0, 50)) / 100 for c in close]
    volume = [D(rng.randint(0, 1000)) for _ in range(n)]
    sessions = [i // 10 for i in range(n)]  # a new session every 10 bars
    return OhlcvSeries(high=high, low=low, close=close, volume=volume, sessions=sessions)


@pytest.mark.parametrize(
    "name,supplied",
    [
        ("EMA", {"period": 5}),
        ("SMA", {"period": 7}),
        ("RSI", {"period": 6}),
        ("ATR", {"period": 6}),
        ("MACD", {"fast": 3, "slow": 7, "signal": 3}),
        ("VWAP", {}),
    ],
)
def test_prefix_invariance_no_look_ahead(name, supplied):
    """Value at bar i must not change when later bars are removed (replay safety)."""
    n = 60
    data = _random_bars(n, seed=11)
    params = normalize_params(name, supplied)
    full = compute(name, params, data)
    for k in range(1, n):
        prefix = OhlcvSeries(
            high=data.high[:k],
            low=data.low[:k],
            close=data.close[:k],
            volume=data.volume[:k],
            sessions=data.sessions[:k],
        )
        partial = compute(name, params, prefix)
        for key in full:
            assert partial[key] == full[key][:k], f"{name}.{key} changed at prefix {k}"


def test_normalize_params_defaults_and_validation():
    assert normalize_params("EMA", {}) == {"period": 20}
    assert normalize_params("MACD", {}) == {"fast": 12, "slow": 26, "signal": 9}
    assert normalize_params("VWAP", {}) == {}
    with pytest.raises(ValueError):
        normalize_params("EMA", {"fast": 5})  # EMA takes no fast
    with pytest.raises(ValueError):
        normalize_params("MACD", {"fast": 26, "slow": 12})
    with pytest.raises(ValueError):
        normalize_params("EMA", {"period": 0})
    with pytest.raises(ValueError):
        normalize_params("NOPE", {})
