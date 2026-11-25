"""Configurable SYNTHETIC seed levels (D60 step 3) and the NIFTY 50 / NIFTY walk alignment."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from app.data.synthetic import SEED_LEVELS, SyntheticAdapter, seed_price

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def test_index_seed_levels_are_the_documented_synthetic_placeholders():
    assert seed_price("NIFTY") == Decimal("24000")
    assert seed_price("BANKNIFTY") == Decimal("52000")
    assert SEED_LEVELS["NIFTY"] == Decimal("24000")


def test_the_first_daily_open_starts_from_the_seed_level():
    adapter = SyntheticAdapter(now=NOW)
    bars = adapter.fetch(symbol="NIFTY", exchange="NSE", timeframe="1d").bars
    assert bars[0].open == Decimal("24000")


def test_nifty_50_and_nifty_share_one_walk():
    adapter = SyntheticAdapter(now=NOW)
    alias = adapter.fetch(symbol="NIFTY 50", exchange="NSE", timeframe="1d").bars
    plain = adapter.fetch(symbol="NIFTY", exchange="NSE", timeframe="1d").bars
    assert [(b.ts_utc, b.close) for b in alias] == [(b.ts_utc, b.close) for b in plain]
