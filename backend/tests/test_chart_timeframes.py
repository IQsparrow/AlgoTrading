"""C-2 chart timeframes built on read (D131, docs/16 section 7)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.api.candles as candles_api
import app.api.indicators as indicators_api
from app.core.errors import ValidationError
from app.core.time import IST, to_ist
from app.data.chart_timeframes import load_chart_rows, parse_chart_timeframe, resample
from app.db.models import Candle, Instrument

API = "/api/v1"


def ist(day: date, hh: int, mm: int) -> datetime:
    return IST.localize(datetime(day.year, day.month, day.day, hh, mm)).astimezone(UTC)


def bar(ts: datetime, tf: str, i: int, oi: str | None = None, flags: str = "") -> Candle:
    base = Decimal(100 + i)
    return Candle(
        instrument_id="inst",
        timeframe=tf,
        ts_utc=ts,
        open=base,
        high=base + Decimal("2.5"),
        low=base - Decimal("1.25"),
        close=base + Decimal("1"),
        volume=Decimal(10),
        open_interest=None if oi is None else Decimal(oi),
        quality_flags=flags,
    )


def session(day: date, minutes: int, tf: str) -> list[Candle]:
    """One full NSE session (09:15 to 15:30) of `minutes` bars."""
    count = 375 // minutes
    return [bar(ist(day, 9, 15) + timedelta(minutes=minutes * i), tf, i) for i in range(count)]


def ist_clock(candle: Candle) -> str:
    return to_ist(candle.ts_utc).strftime("%H:%M")


DAY = date(2026, 12, 22)  # a Tuesday


@pytest.mark.parametrize(
    ("code", "base", "factor"),
    [
        ("5m", "5m", 1),
        ("1d", "1d", 1),
        ("2m", "1m", 2),
        ("10m", "5m", 2),
        ("25m", "5m", 5),
        ("45m", "15m", 3),
        ("75m", "15m", 5),
        ("125m", "5m", 25),
        ("120m", "60m", 2),
        ("240m", "60m", 4),
        ("375m", "15m", 25),
        ("1w", "1d", 7),
        ("1mo", "1d", 23),
        ("12mo", "1d", 264),
    ],
)
def test_each_timeframe_reads_the_largest_stored_divisor(code: str, base: str, factor: int):
    tf = parse_chart_timeframe(code)
    assert (tf.base, tf.factor) == (base, factor)


@pytest.mark.parametrize("code", ["0m", "376m", "7m0", "1h", "2d", "1W", "", "m"])
def test_unsupported_timeframes_are_refused(code: str):
    with pytest.raises(ValidationError, match="unsupported chart timeframe"):
        parse_chart_timeframe(code)


def test_75_minute_buckets_start_at_0915_and_end_with_the_session():
    bars = resample(session(DAY, 15, "15m"), parse_chart_timeframe("75m"))

    assert [ist_clock(b) for b in bars] == ["09:15", "10:30", "11:45", "13:00", "14:15"]
    assert all(b.volume == Decimal(50) for b in bars)  # five 15m bars each


def test_125_minute_buckets_give_three_bars_a_day():
    bars = resample(session(DAY, 5, "5m"), parse_chart_timeframe("125m"))

    assert [ist_clock(b) for b in bars] == ["09:15", "11:20", "13:25"]


def test_a_bucket_never_crosses_into_the_next_day():
    rows = session(DAY, 15, "15m") + session(DAY + timedelta(days=1), 15, "15m")
    bars = resample(rows, parse_chart_timeframe("240m"))

    assert [(to_ist(b.ts_utc).day, ist_clock(b)) for b in bars] == [
        (22, "09:15"),
        (22, "13:15"),
        (23, "09:15"),
        (23, "13:15"),
    ]


def test_ohlc_volume_open_interest_and_flags_combine_in_decimal():
    rows = [
        bar(ist(DAY, 9, 15), "5m", 0, oi="1000"),
        bar(ist(DAY, 9, 20), "5m", 3, flags="GAP"),
        bar(ist(DAY, 9, 25), "5m", 1, oi="1200", flags="CARRY,GAP"),
    ]
    [out] = resample(rows, parse_chart_timeframe("25m"))

    assert out.timeframe == "25m"
    assert out.ts_utc == ist(DAY, 9, 15)
    assert out.open == Decimal("100")
    assert out.high == Decimal("105.5")
    assert out.low == Decimal("98.75")
    assert out.close == Decimal("102")
    assert out.volume == Decimal("30")
    assert out.open_interest == Decimal("1200")
    assert out.quality_flags == "CARRY,GAP"
    assert all(isinstance(v, Decimal) for v in (out.open, out.high, out.low, out.close))


def test_weekly_and_monthly_group_by_ist_calendar_and_keep_the_first_trading_day():
    # Daily bars carry IST midnight. Mon 28 Dec 2026 to Fri 8 Jan 2027, with 1 Jan a holiday.
    days = [date(2026, 12, 28) + timedelta(days=d) for d in range(12)]
    trading = [d for d in days if d.weekday() < 5 and d != date(2027, 1, 1)]
    rows = [bar(ist(d, 0, 0), "1d", i) for i, d in enumerate(trading)]

    weeks = resample(rows, parse_chart_timeframe("1w"))
    months = resample(rows, parse_chart_timeframe("1mo"))

    assert [to_ist(b.ts_utc).date() for b in weeks] == [date(2026, 12, 28), date(2027, 1, 4)]
    assert [b.volume for b in weeks] == [Decimal(40), Decimal(50)]  # 4 days, then 5
    assert [to_ist(b.ts_utc).date() for b in months] == [date(2026, 12, 28), date(2027, 1, 4)]
    assert [b.volume for b in months] == [Decimal(40), Decimal(50)]


def test_quarters_halves_and_years_follow_the_calendar():
    days = [date(2026, m, 15) for m in range(1, 13)] + [date(2027, 2, 15)]
    rows = [bar(ist(d, 0, 0), "1d", i) for i, d in enumerate(days)]

    def starts(code: str) -> list[date]:
        return [to_ist(b.ts_utc).date() for b in resample(rows, parse_chart_timeframe(code))]

    assert starts("3mo") == [date(2026, m, 15) for m in (1, 4, 7, 10)] + [date(2027, 2, 15)]
    assert starts("6mo") == [date(2026, 1, 15), date(2026, 7, 15), date(2027, 2, 15)]
    assert starts("12mo") == [date(2026, 1, 15), date(2027, 2, 15)]


# --- through the database and the API ---------------------------------------------------------


@pytest.fixture
def nse(db: Session, monkeypatch) -> Instrument:
    # No provisioning: the test stores exactly the bars it needs.
    monkeypatch.setattr(candles_api, "ensure_market_data", lambda *a, **k: False)
    monkeypatch.setattr(indicators_api, "ensure_market_data", lambda *a, **k: False)
    inst = Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", name="Nifty 50")
    db.add(inst)
    db.commit()
    for d in range(3):
        for row in session(DAY + timedelta(days=d), 5, "5m"):
            row.instrument_id = inst.id
            db.add(row)
    db.commit()
    return inst


def test_a_page_never_starts_with_a_cut_bucket(db: Session, nse: Instrument):
    # The read of 15 base rows hit its limit, so its oldest bucket (14:15) may be cut: dropped.
    bars = load_chart_rows(db, nse.id, "25m", start=None, end=None, limit=2)

    assert [ist_clock(b) for b in bars] == ["14:40", "15:05"]
    assert all(b.volume == Decimal(50) for b in bars)  # full 5 x 5m buckets


def test_forward_window_drops_a_cut_bucket_at_the_newer_edge(db: Session, nse: Instrument):
    bars = load_chart_rows(db, nse.id, "25m", start=ist(DAY, 9, 15), end=None, limit=2)

    assert [ist_clock(b) for b in bars] == ["09:15", "09:40"]
    assert all(b.volume == Decimal(50) for b in bars)


def test_candles_route_serves_a_derived_timeframe(
    client: TestClient, auth_headers: dict, nse: Instrument
):
    response = client.get(
        f"{API}/candles",
        params={"instrument_id": nse.id, "timeframe": "125m", "limit": 50},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    rows = response.json()
    assert len(rows) == 9  # three days, three bars each
    assert rows[0][0] == ist(DAY, 9, 15).isoformat()
    assert rows[1][0] == ist(DAY, 11, 20).isoformat()
    assert Decimal(rows[0][5]) == Decimal(250)  # 25 x 5m bars


def test_candles_route_refuses_an_unknown_timeframe(
    client: TestClient, auth_headers: dict, nse: Instrument
):
    response = client.get(
        f"{API}/candles",
        params={"instrument_id": nse.id, "timeframe": "7x"},
        headers=auth_headers,
    )

    assert response.status_code == 422
    assert "unsupported chart timeframe" in response.json()["error"]["message"]


def test_indicators_run_on_the_derived_bars(
    client: TestClient, auth_headers: dict, nse: Instrument
):
    response = client.get(
        f"{API}/indicators",
        params={"instrument_id": nse.id, "timeframe": "25m", "name": "SMA", "period": 2},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["timeframe"] == "25m"
    times = [t for t, _ in body["series"]["value"]]
    assert len(times) == 45  # 15 x 25m bars a day, three days
    assert times[1] == ist(DAY, 9, 40).isoformat()


def test_a_forex_pair_keeps_the_stored_timeframes(
    client: TestClient, auth_headers: dict, db: Session, nse: Instrument
):
    pair = Instrument(symbol="EURUSD", exchange="FX", segment="FX", name="EUR/USD")
    db.add(pair)
    db.commit()

    response = client.get(
        f"{API}/candles",
        params={"instrument_id": pair.id, "timeframe": "25m"},
        headers=auth_headers,
    )

    assert response.status_code == 422
    assert "Indian instruments" in response.json()["error"]["message"]
