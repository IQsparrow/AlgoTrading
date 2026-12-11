"""I-2F live option chain fixes: spot on demand (1), futures for a weekly expiry (2), OI change
(3), REST fill past the stream cap with quote age (4), one subscription count (5), PCR and max
pain from live OI (6). Fake quotes only; no broker is called."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.api.fno as fno_api
from app.core.errors import AppError
from app.core.time import IST
from app.db.models import Instrument
from app.live.feed import Frame
from app.live.master import nse_venue
from app.live.quote_subscriptions import QuoteSubscriptionManager
from app.live.quotes import Quote, QuoteBook, QuoteRules
from app.options.live_chain import LiveQuotes, RestBudget, build_live_chain

pytestmark = pytest.mark.usefixtures("live_spots")

WEEKLY = date(2027, 12, 9)
NOW = IST.localize(datetime(2026, 11, 26, 10, 0)).astimezone(UTC)
RULES = QuoteRules()
SPOT_KEY = ("NSE", "26000")  # NIFTY 50 in the live_spots fixture


class FakeFeed:
    def __init__(self) -> None:
        self.keys: set[tuple[str, str]] = set()

    def subscribe(self, keys):
        self.keys.update(keys)

    def unsubscribe(self, keys):
        self.keys.difference_update(keys)


class FakePull:
    """GetQuotes stand-in: writes the canned reply into the book like the real pull does."""

    def __init__(self, book: QuoteBook, replies: dict[str, dict[str, str]]) -> None:
        self.book = book
        self.replies = replies
        self.calls: list[tuple[str, str]] = []

    def __call__(self, exchange: str, token: str, now: datetime) -> Quote | None:
        self.calls.append((exchange, token))
        data = self.replies.get(token)
        if data is None:
            return None
        self.book.apply(Frame(kind="tf", exchange=exchange, token=token, data=data), now)
        return self.book.get(exchange, token)


def _contract(db: Session, segment: str, expiry: date, token: str, **extra) -> Instrument:
    strike = extra.get("strike")
    right = extra.get("option_type")
    row = Instrument(
        symbol=f"NIFTY-{segment}-{expiry.isoformat()}-{strike or ''}-{right or ''}",
        exchange="NSE",
        segment=segment,
        name="x",
        underlying_symbol="NIFTY",
        expiry_date=expiry,
        lot_size=75,
        tick_size=Decimal("0.05"),
        instrument_token=token,
        data_source="scrip_master",
        active=True,
        **extra,
    )
    db.add(row)
    db.commit()
    return row


def _option(db: Session, strike: str, right: str, token: str, expiry: date = WEEKLY):
    return _contract(db, "OPT", expiry, token, strike=Decimal(strike), option_type=right)


def _live(book: QuoteBook, pull=None, cap: int = 100, **kwargs) -> LiveQuotes:
    return LiveQuotes(
        quotes=book,
        exchange_of=nse_venue,
        pull=pull,
        subscriptions=QuoteSubscriptionManager(cap, FakeFeed()),
        budget=RestBudget(1000),
        **kwargs,
    )


def _put(book: QuoteBook, key: tuple[str, str], at: datetime, **data: str) -> None:
    book.apply(Frame(kind="tf", exchange=key[0], token=key[1], data=data), at)


# Item 1 ---------------------------------------------------------------------------------------


def test_item1_no_live_index_yet_subscribes_it_and_uses_one_rest_quote(db: Session):
    _option(db, "24000", "CE", "61001")
    book = QuoteBook()
    pull = FakePull(book, {"26000": {"lp": "24010"}})
    live = _live(book, pull)

    chain = build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=live)
    assert chain is not None
    assert chain.spot == Decimal("24010") and chain.spot_source == "live"
    assert chain.atm == Decimal("24000")
    assert pull.calls[0] == SPOT_KEY and pull.calls.count(SPOT_KEY) == 1
    assert live.subscriptions is not None
    assert "option-chain" in live.subscriptions.holders(*SPOT_KEY)


def test_item1_a_streamed_index_quote_needs_no_rest_call(db: Session):
    book = QuoteBook()
    _put(book, SPOT_KEY, NOW - timedelta(seconds=1), lp="24120")
    pull = FakePull(book, {})
    chain = build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=_live(book, pull))
    assert chain is not None and chain.spot == Decimal("24120")
    assert SPOT_KEY not in pull.calls


def test_item1_no_stream_and_no_rest_answer_gives_no_chain(db: Session):
    book = QuoteBook()
    pull = FakePull(book, {})
    assert build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=_live(book, pull)) is None
    assert pull.calls == [SPOT_KEY]


def test_item1_route_says_no_price_yet_with_retry_and_error_shape(
    client: TestClient, auth_headers, monkeypatch
):
    book = QuoteBook()
    live = _live(book, FakePull(book, {}))
    monkeypatch.setattr(fno_api, "_chain_live_quotes", lambda: live)
    monkeypatch.setattr(fno_api, "now_utc", lambda: NOW)
    r = client.get(
        "/api/v1/fno/chain/live",
        params={"underlying": "NIFTY", "expiry": WEEKLY.isoformat()},
        headers=auth_headers,
    )
    assert r.status_code == 503
    error = r.json()["error"]
    assert error["code"] == "NO_PRICE_YET"
    assert error["message"] == "No NIFTY price yet; retry in a few seconds."
    assert error["details"] == {
        "underlying": "NIFTY",
        "retry_after_seconds": 5,
        "reason": "no quote received yet",
    }


def test_item1_route_builds_the_chain_from_a_rest_spot(
    client: TestClient, auth_headers, db: Session, monkeypatch
):
    _option(db, "24000", "CE", "61002")
    _contract(db, "FUT", date(2027, 12, 30), "62001")
    book = QuoteBook()
    pull = FakePull(
        book,
        {
            "26000": {"lp": "24010"},
            "62001": {"lp": "24100.5"},
            "61002": {"lp": "120", "bp1": "119.5", "sp1": "120.5", "oi": "1000", "poi": "900"},
        },
    )
    monkeypatch.setattr(fno_api, "_chain_live_quotes", lambda: _live(book, pull))
    monkeypatch.setattr(fno_api, "now_utc", lambda: NOW)
    r = client.get(
        "/api/v1/fno/chain/live",
        params={"underlying": "NIFTY", "expiry": WEEKLY.isoformat()},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["spot"] == "24010" and data["spot_source"] == "live"
    assert data["futures_price"] == "24100.5" and data["futures_expiry"] == "2027-12-30"
    assert data["futures_symbol"].startswith("NIFTY-FUT-2027-12-30")
    assert data["quotes_subscribed"] == 3 and data["quotes_refused"] == 0
    assert data["rest_quotes"] == 3 and data["rest_error"] is None
    row = data["rows"][0]
    assert row["premium"] == "120" and row["quote_age_seconds"] == 0.0
    assert row["quote_source"] == "live" and row["oi"] == "1000"
    assert row["oi_change"] == "100"  # the QuoteBook keeps poi, so the OI change is known


# Item 2 ---------------------------------------------------------------------------------------


def test_item2_a_weekly_expiry_shows_the_nearest_later_monthly_future(db: Session):
    _contract(db, "FUT", date(2027, 11, 25), "62010")  # expires before the weekly: not used
    _contract(db, "FUT", date(2027, 12, 30), "62011")  # the monthly after the weekly
    _contract(db, "FUT", date(2028, 1, 27), "62012")  # later still: not the nearest
    book = QuoteBook()
    _put(book, SPOT_KEY, NOW, lp="24010")
    _put(book, ("NFO", "62011"), NOW, lp="24150")
    _put(book, ("NFO", "62010"), NOW, lp="1")
    _put(book, ("NFO", "62012"), NOW, lp="2")

    chain = build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=_live(book))
    assert chain is not None
    assert chain.futures_price == Decimal("24150")
    assert chain.futures_expiry == date(2027, 12, 30)


def test_item2_a_future_expiring_the_same_day_is_still_used(db: Session):
    _contract(db, "FUT", WEEKLY, "62020")
    book = QuoteBook()
    _put(book, SPOT_KEY, NOW, lp="24010")
    _put(book, ("NFO", "62020"), NOW, lp="24060")
    chain = build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=_live(book))
    assert chain is not None and chain.futures_price == Decimal("24060")


# Item 3 ---------------------------------------------------------------------------------------


def test_item3_oi_change_comes_from_the_quote_and_is_null_when_it_does_not_say(db: Session):
    _option(db, "24000", "CE", "61010")
    _option(db, "24000", "PE", "61011")
    _option(db, "24050", "CE", "61012")
    book = QuoteBook()
    _put(book, SPOT_KEY, NOW, lp="24010")
    _put(book, ("NFO", "61010"), NOW, lp="100", oi="1500")
    book.get("NFO", "61010").prev_open_interest = Decimal("1000")  # type: ignore[union-attr]
    _put(book, ("NFO", "61011"), NOW, lp="90", oi="800")  # no previous OI in the quote
    # 61012 has no quote at all

    chain = build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=_live(book))
    assert chain is not None
    rows = {f"{int(r.strike)}{r.right}": r for r in chain.rows}
    assert rows["24000CE"].oi_change == Decimal("500")
    assert rows["24000PE"].oi_change is None and rows["24000PE"].oi == Decimal("800")
    assert rows["24050CE"].oi_change is None and rows["24050CE"].oi is None
    assert rows["24000PE"].to_json()["oi_change"] is None


def test_item3_the_rest_quote_keeps_the_previous_close_oi():
    from app.brokers.flattrade import stack_from

    book = QuoteBook()
    client = SimpleNamespace(
        call=lambda endpoint, values: {"lp": "101", "oi": "1500", "poi": "1200"},
        login_url=lambda: None,
        exchange_code=lambda code: None,
        download_scrip_master=lambda: "",
    )
    stack = stack_from(client=client, sessions=None, feed=None, quotes=book)  # type: ignore[arg-type]
    quote = stack.pull_quote("NFO", "61020", NOW)
    assert quote is not None and quote.open_interest == Decimal("1500")
    from app.options.live_chain import oi_change

    assert oi_change(quote) == Decimal("300")


# Item 4 ---------------------------------------------------------------------------------------


def _ten_legs(db: Session) -> None:
    token = 61100
    for strike in ("23900", "23950", "24000", "24050", "24100"):
        for right in ("CE", "PE"):
            _option(db, strike, right, str(token))
            token += 1


def test_item4_legs_past_the_cap_are_rest_filled_within_the_budget(db: Session):
    _ten_legs(db)
    book = QuoteBook()
    _put(book, SPOT_KEY, NOW, lp="24010")
    replies = {str(t): {"lp": "50", "bp1": "49.5", "sp1": "50.5"} for t in range(61100, 61110)}
    pull = FakePull(book, replies)
    live = _live(book, pull, cap=3, per_request=4)

    chain = build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=live)
    assert chain is not None and len(chain.rows) == 10
    assert chain.subscribed == 3 and chain.refused == 8  # index + 2 nearest legs held
    assert chain.rest_calls == 4 and len(pull.calls) == 4
    filled = [row for row in chain.rows if row.premium is not None]
    empty = [row for row in chain.rows if row.premium is None]
    assert len(filled) == 4 and len(empty) == 6
    assert all(row.quote_age_seconds == 0.0 for row in filled)
    for row in empty:
        assert (row.bid, row.ask, row.quote_age_seconds, row.quote_source) == (
            None,
            None,
            None,
            None,
        )
    # Nearest the ATM first (24000, then the lower of the two 50-point neighbours).
    assert {row.strike for row in filled} == {Decimal("24000"), Decimal("23950")}


def test_item4_the_shared_minute_budget_and_wall_time_cap_rest_calls(db: Session):
    _ten_legs(db)
    book = QuoteBook()
    _put(book, SPOT_KEY, NOW, lp="24010")
    replies = {str(t): {"lp": "50"} for t in range(61100, 61110)}
    pull = FakePull(book, replies)
    live = _live(book, pull, per_request=10)
    live.budget = RestBudget(2)
    build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=live)
    assert len(pull.calls) == 2

    ticks = iter([0.0, 0.0, 0.5, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0])
    pull2 = FakePull(QuoteBook(), replies)
    live2 = _live(pull2.book, pull2, per_request=10, clock=lambda: next(ticks))
    _put(pull2.book, SPOT_KEY, NOW, lp="24010")
    build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=live2)
    assert len(pull2.calls) == 2  # the third call would start after the 3 s limit


def test_item4_a_zero_price_stays_empty_and_age_follows_the_quote(db: Session):
    _option(db, "24000", "CE", "61200")
    _option(db, "24000", "PE", "61201")
    book = QuoteBook()
    _put(book, SPOT_KEY, NOW, lp="24010")
    _put(book, ("NFO", "61201"), NOW - timedelta(seconds=7), lp="80", bp1="79", sp1="81")
    pull = FakePull(book, {"61200": {"lp": "0", "bp1": "0", "sp1": "0"}})
    chain = build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=_live(book, pull))
    assert chain is not None
    ce, pe = sorted(chain.rows, key=lambda r: r.right)
    assert (ce.premium, ce.bid, ce.ask, ce.quote_age_seconds) == (None, None, None, None)
    assert pe.premium == Decimal("80") and pe.quote_age_seconds == 7.0
    assert pull.calls == [("NFO", "61200")]  # the fresh streamed leg needed no REST call


def test_item4_a_failed_rest_call_stops_the_rest_and_leaves_legs_empty(db: Session):
    _ten_legs(db)
    book = QuoteBook()
    _put(book, SPOT_KEY, NOW, lp="24010")
    calls: list[str] = []

    def failing(exchange: str, token: str, now: datetime) -> Quote | None:
        calls.append(token)
        raise AppError("GetQuotes failed: rate limited")

    live = _live(book, failing)
    chain = build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=live)
    assert chain is not None and len(calls) == 1
    assert chain.rest_error == "GetQuotes failed: rate limited"
    assert all(row.premium is None for row in chain.rows)


# Item 5 ---------------------------------------------------------------------------------------


def test_item5_a_new_chain_request_releases_strikes_it_no_longer_shows(db: Session):
    _ten_legs(db)
    book = QuoteBook()
    _put(book, SPOT_KEY, NOW, lp="24010")
    live = _live(book)
    manager = live.subscriptions
    assert manager is not None
    manager.acquire("NFO", "61100", "watchlist")  # 23900 CE, also on a watchlist
    build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, strikes_each_side=2, live=live)
    assert "option-chain" in manager.holders("NFO", "61100")
    _put(book, SPOT_KEY, NOW, lp="24210")  # ATM moves to 24200: 23900 leaves the window
    build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, strikes_each_side=2, live=live)
    assert manager.holders("NFO", "61100") == {"watchlist"}
    assert manager.holders("NFO", "61108") == {"option-chain"}  # 24100 CE still shown
    assert manager.holders("NFO", "61104") == set()  # 24000 CE left the window: idle


def test_item5_the_chain_and_the_instrument_quote_use_one_manager(
    client: TestClient, auth_headers, db: Session, monkeypatch
):
    import app.live.runtime as runtime_module
    from app.live import quote_subscriptions

    book = QuoteBook()
    feed = FakeFeed()
    option = _option(db, "24000", "CE", "61300")
    pull = FakePull(book, {"61300": {"lp": "55"}, "26000": {"lp": "24010"}})
    stack = SimpleNamespace(
        exchange_of=nse_venue,
        pull_quote=pull,
        sessions=SimpleNamespace(current=lambda: object()),
    )
    runtime = SimpleNamespace(
        settings=SimpleNamespace(live_max_subscriptions=2, feed_stale_seconds=10),
        feed=feed,
        quotes=book,
        stack=stack,
    )
    monkeypatch.setattr(runtime_module, "get_runtime", lambda: runtime)
    monkeypatch.setattr(runtime_module, "live_stack", lambda: stack)
    monkeypatch.setattr(quote_subscriptions, "_manager", None)

    live = fno_api._chain_live_quotes()
    assert live is not None
    manager = quote_subscriptions.get_quote_subscription_manager(2, feed)
    assert live.subscriptions is manager
    manager.acquire("NSE", "1", "a")
    manager.acquire("NSE", "2", "b")  # every slot held

    r = client.get(f"/api/v1/instruments/{option.id}/quote", headers=auth_headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ltp"] == "55" and data["subscribed"] is False
    assert "full" in data["subscription_note"]
    assert manager.subscribed() == [("NSE", "1"), ("NSE", "2")]  # nothing held was dropped

    manager.release("NSE", "2", "b")
    r = client.get(f"/api/v1/instruments/{option.id}/quote", headers=auth_headers)
    assert r.json()["subscribed"] is True
    assert ("NFO", "61300") in manager.subscribed()
    assert manager.holders("NFO", "61300") == set()  # one answer, no lasting hold


# Item 6 ---------------------------------------------------------------------------------------


def test_item6_pcr_and_max_pain_from_live_oi_stay_decimal(db: Session):
    _option(db, "23950", "CE", "61400")
    _option(db, "23950", "PE", "61401")
    _option(db, "24000", "CE", "61402")
    _option(db, "24000", "PE", "61403")
    _option(db, "24050", "CE", "61404")
    _option(db, "24050", "PE", "61405")
    book = QuoteBook()
    _put(book, SPOT_KEY, NOW, lp="24010")
    oi = {"61400": "100", "61401": "300", "61402": "200", "61403": "100", "61404": "500"}
    for token, value in oi.items():  # 61405 has a price but no OI: skipped, not zero
        _put(book, ("NFO", token), NOW, lp="10", oi=value)
    _put(book, ("NFO", "61405"), NOW, lp="10")

    chain = build_live_chain(db, "NIFTY", WEEKLY, NOW, RULES, live=_live(book))
    assert chain is not None
    assert chain.put_call_ratio == Decimal("400") / Decimal("800")
    assert isinstance(chain.put_call_ratio, Decimal)
    # Pain at 23950: puts above (24000 x100 -> 50x100) = 5000
    # Pain at 24000: calls below (23950 x100 -> 50x100) + puts above (none with OI) = 5000
    # Pain at 24050: calls 23950 (100x100) + 24000 (50x200) = 20000
    assert chain.max_pain == Decimal("23950")
    assert isinstance(chain.max_pain, Decimal)
