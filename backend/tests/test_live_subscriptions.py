"""Subscriptions follow the live deployments (docs/20 section 2.3): queued frames reach the socket,
a stopped deployment is unsubscribed, the option window is built only for option strategies, and
the cap refuses a deployment that would exceed it."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from app.backtest.costs import IN_EQUITY_INTRADAY_V1
from app.core.config import get_settings
from app.core.errors import ValidationError
from app.core.time import IST
from app.db.models import Instrument, PaperDeployment
from app.live import subscriptions
from app.live.fake_feed import FakeFeedTransport
from app.live.feed import FlattradeFeed
from app.live.quotes import QuoteBook, rules_from_settings
from app.live.runner import LiveRunner
from app.live.session import SessionStore
from app.live.subscriptions import WINDOW_KEYS, projected_keys, require_capacity
from app.paper.engine import EngineState, OpenPosition
from tests.test_live_steps import _contract, _dsl, _user, _version

pytestmark = pytest.mark.usefixtures("live_spots")

NOW = IST.localize(datetime(2026, 11, 26, 10, 0)).astimezone(UTC)


def _feed(transport: FakeFeedTransport | None = None) -> FlattradeFeed:
    return FlattradeFeed(
        url="wss://feed.test/",
        credentials=lambda: None,
        transport_factory=lambda: transport or FakeFeedTransport([]),
        quotes=QuoteBook(),
        clock=lambda: NOW,
        stale_seconds=10,
    )


def _as_frames(frames: list[str]) -> list[dict]:
    return [json.loads(f) for f in frames]


# Queue and wire -----------------------------------------------------------------------------


def test_queued_changes_keep_their_order_and_share_a_frame_per_kind():
    feed = _feed()
    feed.state = "CONNECTED"
    feed.subscribe([("NFO", "35001"), ("NFO", "35002")])
    feed.unsubscribe([("NFO", "35001")])
    feed.subscribe([("NFO", "35001")])  # back again: subscribe after unsubscribe is kept in order
    assert _as_frames(feed.drain_frames()) == [
        {"t": "t", "k": "NFO|35001#NFO|35002"},
        {"t": "u", "k": "NFO|35001"},
        {"t": "t", "k": "NFO|35001"},
    ]
    assert feed.drain_frames() == []


def test_nothing_is_queued_while_disconnected_and_a_snapshot_supersedes_the_queue():
    feed = _feed()
    feed.subscribe([("NFO", "35001")])  # IDLE: no queue; the next connect sends the full set
    assert feed.drain_frames() == []
    feed.state = "CONNECTED"
    feed.subscribe([("NFO", "35002")])
    snapshot = _as_frames(feed.subscribe_frames())
    assert snapshot == [{"t": "t", "k": "NFO|35001#NFO|35002"}]
    assert feed.drain_frames() == []


def test_unsubscribe_removes_the_contract_from_the_next_snapshot():
    feed = _feed()
    feed.subscribe([("NFO", "35001"), ("NFO", "35002")])
    feed.unsubscribe([("NFO", "35001")])
    assert _as_frames(feed.subscribe_frames()) == [{"t": "t", "k": "NFO|35002"}]


async def test_a_queued_change_reaches_the_socket_on_the_next_flush():
    transport = FakeFeedTransport([])
    feed = _feed(transport)
    feed.state = "CONNECTED"
    feed.subscribe([("NFO", "35001")])
    stop = asyncio.Event()
    task = asyncio.create_task(feed._flush_loop(transport, stop))
    await asyncio.sleep(0)  # one pass of the flush loop
    stop.set()
    task.cancel()
    assert _as_frames(transport.sent) == [{"t": "t", "k": "NFO|35001"}]


# Runner: stop and window ---------------------------------------------------------------------


def _runner(session_factory, feed: FlattradeFeed) -> LiveRunner:
    sessions = SessionStore(clock=lambda: NOW)
    runner = LiveRunner(
        session_factory=session_factory,
        sessions=sessions,
        quotes=feed.quotes,
        rules=rules_from_settings(get_settings()),
        settings=get_settings(),
    )
    runner.attach(feed)
    return runner


def _live_deployment(db: Session, user, instrument: Instrument, *, option: bool) -> PaperDeployment:
    dsl = _dsl(option=option)
    version = _version(db, user, dsl)
    dep = PaperDeployment(
        account_id="acct-" + instrument.symbol,
        strategy_version_id=version.id,
        instrument_id=instrument.id,
        mode="paper-live",
        timeframe="5m",
        from_ts=NOW,
        slippage_bps=Decimal("0"),
        cost_model_id="in_fno_v1",
        enabled=True,
        engine_state_json={},
    )
    db.add(dep)
    db.commit()
    db.refresh(dep)
    return dep


def test_a_stopped_deployment_is_unsubscribed_and_its_minute_builder_is_dropped(
    db: Session, session_factory
):
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-STOP", "35071")
    dep = _live_deployment(db, user, fut, option=False)
    feed = _feed()
    runner = _runner(session_factory, feed)
    runner._refresh_watch(db, NOW)
    key = ("NFO", "35071")
    assert key in runner._subscribed and key in runner._watch
    assert "NFO|35071" in feed.subscriptions

    dep.enabled = False
    db.commit()
    runner._refresh_watch(db, NOW)

    assert key not in runner._subscribed and key not in runner._watch
    assert "NFO|35071" not in feed.subscriptions


def test_a_stopped_deployment_sends_the_unsubscribe_frame_while_connected(
    db: Session, session_factory
):
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-WIRE", "35072")
    dep = _live_deployment(db, user, fut, option=False)
    feed = _feed()
    feed.state = "CONNECTED"
    runner = _runner(session_factory, feed)
    runner._refresh_watch(db, NOW)
    feed.drain_frames()  # the subscribe frame is not the subject of this test

    dep.enabled = False
    db.commit()
    runner._refresh_watch(db, NOW)

    assert _as_frames(feed.drain_frames()) == [{"t": "u", "k": "NFO|35072#NSE|26000"}]


def _held_state() -> dict:
    value = Decimal("1000")
    position = OpenPosition(
        qty=10,
        entry_price=Decimal("100"),
        entry_ts=NOW,
        entry_value=value,
        buy_costs=IN_EQUITY_INTRADAY_V1.leg("BUY", value),
        stop=Decimal("90"),
        target=None,
        min_low=Decimal("100"),
        max_high=Decimal("100"),
        side="LONG",
        instrument_id="35091",
        option_leg=None,
    )
    return EngineState(position=position).to_json()


def test_a_paused_deployment_with_an_open_position_keeps_its_subscription(
    db: Session, session_factory
):
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-PAUSE", "35091")
    dep = _live_deployment(db, user, fut, option=False)
    feed = _feed()
    runner = _runner(session_factory, feed)
    runner._refresh_watch(db, NOW)
    assert ("NFO", "35091") in runner._subscribed

    # Pause: no new entries, but the held contract must keep its bars (D89).
    dep.enabled = False
    dep.engine_state_json = _held_state()
    db.commit()
    runner._refresh_watch(db, NOW)

    assert ("NFO", "35091") in runner._subscribed and ("NFO", "35091") in runner._watch
    assert "NFO|35091" in feed.subscriptions


def test_the_option_window_is_built_only_for_option_strategies(
    db: Session, session_factory, monkeypatch
):
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-WINDOW", "35073")
    _live_deployment(db, user, fut, option=False)
    feed = _feed()
    runner = _runner(session_factory, feed)
    calls: list[str] = []

    def window(db_, index, today):
        calls.append(index.symbol)
        return []

    monkeypatch.setattr(runner, "_option_window", window)
    runner._refresh_watch(db, NOW)
    assert calls == []  # a futures deployment never needs option strikes

    option_index = _contract(db, "NIFTY-OPT-DEP", "35074", kind="IDX")
    _live_deployment(db, user, option_index, option=True)
    runner._refresh_watch(db, NOW)
    assert calls  # an option strategy on the live index subscribes its window


# Cap ------------------------------------------------------------------------------------------


def test_the_window_is_counted_once_per_underlying_in_the_worst_case():
    index = SimpleNamespace(
        instrument_token="26000", exchange="NSE", segment="IDX", underlying_symbol="NIFTY"
    )
    fut = SimpleNamespace(
        instrument_token="35071", exchange="NSE", segment="FUT", underlying_symbol="NIFTY"
    )
    assert WINDOW_KEYS == 84  # 21 strikes x (CE, PE) x 2 expiries
    assert projected_keys([(index, True)]) == 1 + 1 + WINDOW_KEYS
    assert projected_keys([(fut, False), (index, True)]) == 2 + 1 + WINDOW_KEYS


def test_a_deployment_over_the_cap_is_refused_with_the_reason(db: Session, monkeypatch):
    monkeypatch.setattr(
        subscriptions, "get_settings", lambda: SimpleNamespace(live_max_subscriptions=50)
    )
    option_index = _contract(db, "NIFTY-CAP-OPT", "26000", kind="IDX")
    with pytest.raises(ValidationError) as caught:
        require_capacity(db, instrument=option_index, is_option=True)
    assert "cap is 50" in caught.value.message
    assert caught.value.details == {"needed": 1 + 1 + WINDOW_KEYS, "cap": 50}


def test_a_deployment_within_the_cap_is_accepted(db: Session, monkeypatch):
    monkeypatch.setattr(
        subscriptions, "get_settings", lambda: SimpleNamespace(live_max_subscriptions=100)
    )
    option_index = _contract(db, "NIFTY-CAP-OK", "26001", kind="IDX")
    require_capacity(db, instrument=option_index, is_option=True)  # 86 keys, cap 100


def test_a_deployment_whose_underlying_has_no_spot_token_does_not_stop_the_others(
    db: Session, session_factory
):
    from app.db.models import FnoUnderlying

    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-NOSPOT", "35081")
    _live_deployment(db, user, fut, option=False)
    db.query(FnoUnderlying).filter(FnoUnderlying.key == "NIFTY").one().spot_instrument_id = None
    db.commit()
    feed = _feed()
    runner = _runner(session_factory, feed)
    runner._refresh_watch(db, NOW)  # must not raise
    assert ("NFO", "35081") in runner._subscribed  # the contract itself is still watched
