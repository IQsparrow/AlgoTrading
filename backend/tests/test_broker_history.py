"""Flattrade history route and service (/candles/history, app.data.broker_history).

Item numbers refer to the review-fix list: 1 timeframe mapping, 2 only missing ranges, 3 one
source per series, 4 paging, 5 not connected, 6 parsing. No real broker is called: a fake answers.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import candles as candles_api
from app.core.security import create_access_token
from app.core.time import IST
from app.data import broker_history
from app.data.broker_history import BrokerAccess, parse_history
from app.db.models import Candle, IngestionJob, Instrument, User
from app.live.errors import BrokerRequestFailed, TokenExpired
from app.live.master import nse_venue

API = "/api/v1/candles"
NOW = datetime(2026, 12, 10, 10, 30, tzinfo=UTC)  # Thu 16:00 IST, market closed
DAY_OPEN_UTC = (3, 45)  # 09:15 IST


def _ist_text(ts: datetime) -> str:
    return ts.astimezone(IST).strftime("%d-%m-%Y %H:%M:%S")


def _row(ts: datetime, price: int, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "stat": "Ok",
        "time": _ist_text(ts),
        "ssboe": str(int(ts.timestamp())),
        "into": f"{price}.05",
        "inth": f"{price + 2}.10",
        "intl": f"{price - 1}.00",
        "intc": f"{price + 1}.15",
        "intv": "150",
        "v": "99999",
    }
    row.update(extra)
    return row


def _session_bars(days: list[int], step_minutes: int, count: int) -> list[datetime]:
    out = []
    for day in days:
        first = datetime(2026, 12, day, *DAY_OPEN_UTC, tzinfo=UTC)
        out.extend(first + timedelta(minutes=step_minutes * i) for i in range(count))
    return out


class FakeBroker:
    """Answers TPSeries/EODChartData from a fixed bar list, filtered by the requested range."""

    def __init__(
        self,
        intraday: list[datetime] | None = None,
        daily: list[str] | None = None,
        *,
        logged_in: bool = True,
        error: Exception | None = None,
    ) -> None:
        self.intraday = intraday or []
        self.daily = daily or []
        self.is_logged_in = logged_in
        self.error = error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, endpoint: str, values: dict[str, Any]) -> Any:
        self.calls.append((endpoint, dict(values)))
        if self.error is not None:
            raise self.error
        if endpoint == "TPSeries":
            st, et = int(values["st"]), int(values["et"])
            return [
                _row(ts, 100 + i)
                for i, ts in enumerate(self.intraday)
                if st <= ts.timestamp() <= et
            ]
        if endpoint == "EODChartData":
            return list(self.daily)
        raise AssertionError(f"unexpected endpoint {endpoint}")

    def access(self) -> BrokerAccess:
        return BrokerAccess(
            call=self.call, exchange_of=nse_venue, logged_in=lambda: self.is_logged_in
        )


@pytest.fixture
def real_index(db: Session) -> Instrument:
    inst = Instrument(
        symbol="NIFTY 50",
        exchange="NSE",
        segment="IDX",
        name="Nifty 50",
        instrument_token="26000",
        underlying_symbol="NIFTY",
        data_source="scrip_master",
    )
    db.add(inst)
    db.commit()
    db.refresh(inst)
    return inst


@pytest.fixture
def use_broker(monkeypatch):
    """Install a fake broker for the route and pin the route's clock."""
    monkeypatch.setattr(candles_api, "now_utc", lambda: NOW)

    def install(fake: FakeBroker | None) -> None:
        monkeypatch.setattr(
            broker_history, "current_broker", lambda: None if fake is None else fake.access()
        )

    return install


def _get(client: TestClient, headers: dict[str, str], **params: Any) -> Any:
    query = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in params.items()}
    if "from_" in query:
        query["from"] = query.pop("from_")
    return client.get(f"{API}/history", params=query, headers=headers)


def _count(db: Session, instrument_id: str, timeframe: str) -> int:
    db.expire_all()
    return db.scalar(
        select(func.count(Candle.id)).where(
            Candle.instrument_id == instrument_id, Candle.timeframe == timeframe
        )
    )


def _synthetic_series(db: Session, inst: Instrument, timeframe: str, n: int = 3) -> None:
    first = datetime(2026, 12, 9, *DAY_OPEN_UTC, tzinfo=UTC)
    for i in range(n):
        p = Decimal(200 + i)
        db.add(
            Candle(
                instrument_id=inst.id,
                timeframe=timeframe,
                ts_utc=first + timedelta(minutes=i),
                open=p,
                high=p,
                low=p,
                close=p,
                volume=Decimal(1),
                quality_flags="",
            )
        )
    db.add(
        IngestionJob(
            source="synthetic",
            instrument_id=inst.id,
            timeframe=timeframe,
            from_ts=datetime(2000, 1, 1, tzinfo=UTC),
            to_ts=datetime(2100, 1, 1, tzinfo=UTC),
            status="SUCCEEDED",
            rows_ingested=n,
        )
    )
    db.commit()


# --- item 6: parsing ---------------------------------------------------------------------------


def test_item6_intraday_rows_parse_to_decimal_and_bad_rows_are_skipped():
    t0 = datetime(2026, 12, 10, 3, 45, tzinfo=UTC)
    payload = [
        _row(t0, 100),  # good, no oi
        _row(t0 + timedelta(minutes=1), 101, oi="12500"),  # good, with oi
        {**_row(t0 + timedelta(minutes=2), 102), "intc": "abc"},  # bad price
        {k: v for k, v in _row(t0 + timedelta(minutes=3), 103).items() if k != "inth"},
        {**_row(t0 + timedelta(minutes=4), 104), "inth": "1.00"},  # high below low
        {**_row(t0 + timedelta(minutes=5), 105), "time": "yesterday", "ssboe": "x"},  # bad time
        "not json",
        42,
        _row(NOW - timedelta(seconds=30), 106),  # forming: opened 30 s ago
    ]
    bars = parse_history(payload, "1m", t0 - timedelta(days=1), NOW, NOW)
    assert [b.ts_utc for b in bars] == [t0, t0 + timedelta(minutes=1)]
    first, second = bars
    assert first.open == Decimal("100.05") and isinstance(first.close, Decimal)
    assert first.volume == Decimal("150")  # interval volume, not the day total
    assert first.open_interest is None
    assert second.open_interest == Decimal("12500")


def test_item6_text_time_is_ist_and_epoch_is_the_fallback():
    t0 = datetime(2026, 12, 10, 3, 45, tzinfo=UTC)
    no_text = {**_row(t0, 100)}
    del no_text["time"]
    bars = parse_history([no_text, _row(t0 + timedelta(minutes=1), 101)], "1m", t0, NOW, NOW)
    assert [b.ts_utc for b in bars] == [t0, t0 + timedelta(minutes=1)]


def test_item6_daily_rows_as_json_strings_or_objects_and_today_is_forming():
    def eod(day: str, ssboe: int | None = None) -> dict[str, Any]:
        row = {"time": day, "into": "24000", "inth": "24100", "intl": "23900", "intc": "24050"}
        row["intv"] = "1000"
        if ssboe is not None:
            row["ssboe"] = str(ssboe)
        return row

    payload = [
        json.dumps(eod("08-DEC-2026")),
        eod("09-Dec-2026"),
        json.dumps(eod("10-DEC-2026")),  # today: forming, dropped
        "{broken",
        json.dumps({"time": "07-DEC-2026", "into": "x"}),
    ]
    bars = parse_history(payload, "1d", datetime(2026, 11, 1, tzinfo=UTC), NOW, NOW)
    ist_midnight = [datetime(2026, 12, d, 18, 30, tzinfo=UTC) for d in (7, 8)]
    assert [b.ts_utc for b in bars] == ist_midnight  # 1d bars open at IST midnight
    assert bars[0].close == Decimal("24050") and bars[0].open_interest is None


def test_item6_request_values_use_unix_seconds_as_strings(
    client, auth_headers, real_index, use_broker
):
    fake = FakeBroker(daily=[])
    use_broker(fake)
    start, end = datetime(2026, 12, 9, 3, 45, tzinfo=UTC), datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
    assert (
        _get(
            client, auth_headers, instrument_id=real_index.id, timeframe="5m", from_=start, to=end
        ).status_code
        == 200
    )
    assert (
        _get(
            client, auth_headers, instrument_id=real_index.id, timeframe="1d", from_=start, to=end
        ).status_code
        == 200
    )
    (tp_name, tp), (eod_name, eod) = fake.calls
    assert tp_name == "TPSeries"
    assert tp["exch"] == "NSE" and tp["token"] == "26000" and tp["intrv"] == "5"
    assert tp["ordersource"] == "API"
    assert tp["st"].isdigit() and tp["et"] == str(int(end.timestamp()))
    assert eod_name == "EODChartData"
    assert eod["sym"] == "NSE:NIFTY 50"
    assert eod["from"].isdigit() and eod["to"] == str(int(end.timestamp()))


# --- item 1: 1h is stored as 60m ---------------------------------------------------------------


def test_item1_hourly_loaded_twice_stores_each_bar_once(
    client, auth_headers, real_index, db, use_broker
):
    hours = _session_bars([8, 9, 10], 60, 7)  # 09:15 .. 15:15 IST
    fake = FakeBroker(hours)
    use_broker(fake)
    start = datetime(2026, 12, 8, 0, 0, tzinfo=UTC)
    first = _get(
        client, auth_headers, instrument_id=real_index.id, timeframe="1h", from_=start, to=NOW
    )
    second = _get(
        client,
        auth_headers,
        instrument_id=real_index.id,
        timeframe="1h",
        from_=start - timedelta(hours=1),
        to=NOW,
    )
    assert first.status_code == 200 and second.status_code == 200
    closed = [h for h in hours if h + timedelta(hours=1) <= NOW]  # 15:15 IST today is forming
    assert _count(db, real_index.id, "60m") == len(closed)
    assert _count(db, real_index.id, "1h") == 0
    assert len(second.json()["items"]) == len(closed)
    jobs = db.scalars(select(IngestionJob).where(IngestionJob.instrument_id == real_index.id))
    assert {(j.source, j.timeframe) for j in jobs} == {("flattrade", "60m")}  # item 3: recorded


def test_item1_overlapping_broker_answer_is_deduplicated(db, real_index):
    hours = _session_bars([9, 10], 60, 7)
    fake = FakeBroker(hours)
    access = fake.access()
    start = datetime(2026, 12, 9, 0, 0, tzinfo=UTC)
    broker_history.load_history(db, real_index, "1h", start, NOW, 100, access, NOW)
    # A broker that ignores the range and answers everything again must not duplicate bars.
    fake.call = lambda endpoint, values: [_row(h, 100) for h in hours]  # type: ignore[method-assign]
    later = NOW + timedelta(hours=2)
    broker_history.load_history(db, real_index, "1h", start, later, 100, fake.access(), later)
    assert _count(db, real_index.id, "60m") == len(hours)


# --- item 2: only missing ranges ---------------------------------------------------------------


def test_item2_covered_range_is_not_asked_again_and_only_the_older_part_is(
    client, auth_headers, real_index, use_broker
):
    fake = FakeBroker(_session_bars([3, 4, 7, 8, 9, 10], 1, 30))
    use_broker(fake)
    start = datetime(2026, 12, 9, 0, 0, tzinfo=UTC)
    _get(client, auth_headers, instrument_id=real_index.id, timeframe="1m", from_=start, to=NOW)
    assert len(fake.calls) == 1
    first_st = int(fake.calls[0][1]["st"])

    _get(client, auth_headers, instrument_id=real_index.id, timeframe="1m", from_=start, to=NOW)
    _get(
        client,
        auth_headers,
        instrument_id=real_index.id,
        timeframe="1m",
        from_=start + timedelta(hours=1),
        to=NOW - timedelta(hours=1),
    )
    assert len(fake.calls) == 1  # fully covered: no broker call

    older = start - timedelta(days=1)
    _get(client, auth_headers, instrument_id=real_index.id, timeframe="1m", from_=older, to=NOW)
    assert len(fake.calls) == 2
    asked = fake.calls[1][1]
    assert int(asked["et"]) == first_st  # only the part older than what was loaded
    assert int(asked["st"]) < first_st


def test_item2_missing_ranges_are_the_gaps_between_covered_spans():
    t = [datetime(2026, 12, 1, tzinfo=UTC) + timedelta(days=d) for d in range(10)]
    covered = broker_history.merge_spans([(t[3], t[5]), (t[2], t[4]), (t[7], t[8])])
    assert covered == [(t[2], t[5]), (t[7], t[8])]
    assert broker_history.missing_ranges(covered, t[1], t[9]) == [
        (t[1], t[2]),
        (t[5], t[7]),
        (t[8], t[9]),
    ]
    assert broker_history.missing_ranges(covered, t[3], t[4]) == []
    assert broker_history.missing_ranges([], t[1], t[2]) == [(t[1], t[2])]


# --- item 3: one source per series -------------------------------------------------------------


def test_item3_synthetic_series_is_refused_and_nothing_is_written(
    client, auth_headers, real_index, db, use_broker
):
    _synthetic_series(db, real_index, "1m")
    fake = FakeBroker(_session_bars([9, 10], 1, 30))
    use_broker(fake)
    response = _get(
        client,
        auth_headers,
        instrument_id=real_index.id,
        timeframe="1m",
        from_=datetime(2026, 12, 9, tzinfo=UTC),
        to=NOW,
    )
    assert response.status_code == 422
    message = response.json()["error"]["message"]
    assert "synthetic bars" in message and "not mixed in" in message
    assert fake.calls == []
    assert _count(db, real_index.id, "1m") == 3
    assert (
        db.scalar(select(func.count(IngestionJob.id)).where(IngestionJob.source == "flattrade"))
        == 0
    )


def test_item3_source_labels_the_series(client, auth_headers, real_index, db, use_broker):
    _synthetic_series(db, real_index, "1m")
    use_broker(FakeBroker(logged_in=False))
    body = _get(client, auth_headers, instrument_id=real_index.id, timeframe="1m").json()
    assert body["source"] == "synthetic" and len(body["items"]) == 3

    use_broker(FakeBroker(_session_bars([9, 10], 5, 10)))
    loaded = _get(
        client,
        auth_headers,
        instrument_id=real_index.id,
        timeframe="5m",
        from_=datetime(2026, 12, 9, tzinfo=UTC),
        to=NOW,
    ).json()
    assert loaded["source"] == "flattrade" and loaded["connected"] is True
    assert loaded["message"] is None
    empty = _get(client, auth_headers, instrument_id=real_index.id, timeframe="15m").json()
    assert empty["source"] is None


def test_item3_delete_synthetic_is_owner_only_and_clears_one_series(
    client, auth_headers, real_index, db, use_broker
):
    _synthetic_series(db, real_index, "1m")
    _synthetic_series(db, real_index, "60m")
    member = User(email="member@local", password_hash="x", role="member")
    db.add(member)
    db.commit()
    as_member = {"Authorization": f"Bearer {create_access_token(member.id)}"}
    url = f"{API}/synthetic"
    params = {"instrument_id": real_index.id, "timeframe": "1h"}
    assert client.delete(url, params=params, headers=as_member).status_code == 403

    response = client.delete(url, params=params, headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == {
        "instrument_id": real_index.id,
        "timeframes": ["60m"],
        "candles_deleted": 3,
        "jobs_deleted": 1,
    }
    assert _count(db, real_index.id, "60m") == 0
    assert _count(db, real_index.id, "1m") == 3  # other timeframe untouched

    use_broker(FakeBroker(_session_bars([9, 10], 60, 7)))
    loaded = _get(
        client,
        auth_headers,
        instrument_id=real_index.id,
        timeframe="1h",
        from_=datetime(2026, 12, 9, tzinfo=UTC),
        to=NOW,
    )
    assert loaded.status_code == 200 and loaded.json()["source"] == "flattrade"


def test_item3_delete_synthetic_refuses_a_synthetic_instrument(client, auth_headers, db):
    synthetic = Instrument(
        symbol="NIFTY-FUT-M-2026-12",
        exchange="NSE",
        segment="FUT",
        name="Synthetic future",
        data_source="synthetic",
    )
    plain = Instrument(symbol="DEMO", exchange="NSE", segment="EQ", name="Demo")  # no source
    db.add_all([synthetic, plain])
    db.commit()
    for inst in (synthetic, plain):
        _synthetic_series(db, inst, "1m")
        response = client.delete(
            f"{API}/synthetic", params={"instrument_id": inst.id}, headers=auth_headers
        )
        assert response.status_code == 422
        assert _count(db, inst.id, "1m") == 3


# --- item 4: paging ----------------------------------------------------------------------------


def _page_all(client, headers, instrument_id, timeframe, start, end, limit) -> list[list[Any]]:
    seen: list[list[Any]] = []
    params: dict[str, Any] = {"from_": start, "to": end}
    for _ in range(100):
        body = _get(
            client, headers, instrument_id=instrument_id, timeframe=timeframe, limit=limit, **params
        ).json()
        seen = body["items"] + seen
        if body["next_from"] is None:
            assert body["next_to"] is None
            return seen
        params = {"from_": body["next_from"], "to": body["next_to"]}
    raise AssertionError("paging did not terminate")


def test_item4_paging_reaches_the_oldest_broker_bar_and_terminates(
    client, auth_headers, real_index, use_broker
):
    bars = _session_bars([2, 3, 4, 8, 9, 10], 1, 20)  # with a weekend and a 3-day gap inside
    use_broker(FakeBroker(bars))
    start = NOW - timedelta(hours=8)
    seen = _page_all(client, auth_headers, real_index.id, "1m", start, NOW, limit=15)
    stamps = [row[0] for row in seen]
    assert stamps == [b.isoformat() for b in bars]  # every bar exactly once, oldest first


def test_item4_paging_of_stored_bars_terminates_when_not_connected(
    client, auth_headers, real_index, db, use_broker
):
    use_broker(FakeBroker(_session_bars([8, 9, 10], 1, 10)))
    _get(
        client,
        auth_headers,
        instrument_id=real_index.id,
        timeframe="1m",
        from_=datetime(2026, 12, 8, tzinfo=UTC),
        to=NOW,
    )
    use_broker(None)
    seen = _page_all(
        client, auth_headers, real_index.id, "1m", NOW - timedelta(hours=2), NOW, limit=4
    )
    assert len(seen) == 30 and len({row[0] for row in seen}) == 30


# --- item 5: not connected ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "fake",
    [None, FakeBroker(logged_in=False), FakeBroker(error=TokenExpired())],
    ids=["no-live-stack", "no-session", "session-expired"],
)
def test_item5_not_connected_returns_stored_bars_with_a_message(
    client, auth_headers, real_index, db, use_broker, fake
):
    use_broker(FakeBroker(_session_bars([9], 1, 5)))
    _get(
        client,
        auth_headers,
        instrument_id=real_index.id,
        timeframe="1m",
        from_=datetime(2026, 12, 9, tzinfo=UTC),
        to=NOW,
    )
    use_broker(fake)
    response = _get(
        client,
        auth_headers,
        instrument_id=real_index.id,
        timeframe="1m",
        from_=datetime(2026, 12, 1, tzinfo=UTC),
        to=NOW,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["connected"] is False
    assert body["message"] == "Not connected to Flattrade. Log in on Settings > Connections."
    assert len(body["items"]) == 5


def test_item5_broker_no_data_answer_is_an_empty_range(db, real_index):
    fake = FakeBroker(error=BrokerRequestFailed('TPSeries failed: Error Occurred : 5 "no data"'))
    page = broker_history.load_history(
        db, real_index, "1m", datetime(2026, 12, 9, tzinfo=UTC), NOW, 10, fake.access(), NOW
    )
    assert page.connected is True and page.message is None and page.bars == []
    assert page.next_from is None  # the broker has nothing older
