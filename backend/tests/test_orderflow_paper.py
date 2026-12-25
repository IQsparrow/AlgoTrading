"""Paper trades on order flow (OF-1201 to OF-1203): fills and fees worked out by hand, the risk
check, one trade a signal, a restart, and a live run equal to a backtest of the same time."""

from __future__ import annotations

import asyncio
import shutil
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.core.security import create_access_token
from app.db.models import OfRun, OfRunNote, OfRunTrade, SystemControl, User
from app.live.controls import GLOBAL_KILL_KEY
from app.orderflow import backtest, runs, signals
from app.orderflow import service as orderflow_service
from app.orderflow.adapters.mock import MOCK_INSTRUMENT
from app.orderflow.flow import DAY, HOUR, MINUTE
from app.orderflow.paper import Decision, Desk, Quote, Settings, State, refuse
from app.orderflow.strategy_alert import Watched
from app.strategies.dsl import StrategyDSL
from tests.test_ai import _connect, fake  # noqa: F401  (fixture)
from tests.test_orderflow_analysis import GOOD, wrapped
from tests.test_orderflow_recorder import BEGIN, Venue, _collector, _recorder, _run
from tests.test_orderflow_replay import found, record
from tests.test_strategy_orderflow import doc, flow, saved

D = Decimal
T = 1_798_200_000_000 // DAY * DAY + 9 * HOUR  # 09:00 UTC, an hour after a funding time
P = 400_000  # 4000.00 in ticks of 0.01; quantities in steps of 0.001


def strategy(**risk) -> StrategyDSL:
    more = {
        "position_sizing": {"method": "fixed_qty", "value": "1"},
        "stop_loss": {"method": "points", "value": "2"},
        "target": {"method": "rr", "value": "2"},
    }
    raw = doc(flow("delta"), timeframe="1m", risk=more | risk)
    raw["short_entry"] = {"type": "group", "op": "AND", "conditions": [flow("delta", "<", "-5")]}
    raw["short_exit"] = {"type": "group", "op": "AND", "conditions": [flow("delta")]}
    return StrategyDSL.model_validate(raw)


def desk(settings=None, state=None, **risk) -> Desk:
    chosen = {"latency_ms": 0, "slippage_ticks": 0, "fee_percent": "0", "funding_percent": "0"}
    return Desk(MOCK_INSTRUMENT, strategy(**risk), Settings(**(chosen | (settings or {}))), state)


def quote(at: int, bid: int, ask: int | None = None, *, bids=None, asks=None) -> Quote:
    """`at` in ms after T; prices in ticks above 4000.00; 100 ounces rest at each best price."""
    ask = bid + 10 if ask is None else ask
    levels = (
        [(P + p, q) for p, q in (bids or [(bid, 100_000)])],
        [(P + p, q) for p, q in (asks or [(ask, 100_000)])],
    )
    return Quote(T + at, P + bid, P + ask, lambda: levels)


def bar(d: Desk, end: int, halt=None, **what) -> None:
    d.bar_over(T + end)
    d.answer(T + end, Decision(T + end, **what), halt)


def opened(side="long", **options) -> Desk:
    """A position of one ounce: a long at 4000.10, a short at 4000.00."""
    d = desk(**options)
    bar(d, 0, **{f"{side}_entry": True})
    d.quote(quote(1500, 0))
    assert d.state.position is not None
    return d


# --- fills and costs, by hand ---------------------------------------------------------------------


def test_a_long_with_every_cost():
    """1.5 oz bought at 4000.10 (1.0) and 4000.20 (0.5), one tick of slippage: 4000.143333..
    Stop 2 below, up to a whole tick: 3998.15. The bid falls to it: sold at 3998.15 less a tick."""
    d = desk(
        {"slippage_ticks": 1, "fee_percent": "0.05", "latency_ms": 200},
        position_sizing={"method": "fixed_qty", "value": "1.5"},
        target=None,
    )
    d.quote(quote(-500, 0))
    bar(d, 0, long_entry=True, features=[{"id": "delta"}])
    book = {"asks": [(10, 1000), (20, 5000)]}
    d.quote(quote(1500, 0, 10, **book))  # the decision is known here
    d.quote(quote(1600, 0, 10, **book))
    assert d.state.position is None  # 200 ms on their way
    d.quote(quote(1700, 0, 10, **book))
    pos = d.state.position
    assert pos is not None and (pos.qty, pos.stop, pos.target) == (1500, D("3998.15"), None)
    value = D("4000.11") + D("0.5") * D("4000.21")
    assert pos.fee == value * D("0.0005")
    assert pos.spread_cost == D("0.05") + D("0.5") * D("0.15")
    assert pos.slippage_cost == D("0.015")
    d.quote(quote(2000, -184))  # 3998.16: not yet
    assert d.state.position is not None
    d.quote(quote(2100, -185))
    (trade,), notes = d.take()
    out = D("3998.14") * D("1.5")
    assert (trade.exit_price, trade.exit_reason, notes) == (D("3998.14"), "stop loss hit", [])
    assert trade.entry_price == D("4000.14333333")
    assert trade.gross == out - value
    assert trade.fees == (value + out) * D("0.0005")
    assert trade.net == trade.gross - trade.fees and trade.funding == 0
    assert d.state.cash == D(10_000) + trade.net
    assert trade.spread_cost == D("0.125") + D("0.05") * D("1.5")
    assert (trade.signal_ms, trade.entry_ms, trade.exit_ms) == (T, T + 1700, T + 2100)
    assert trade.entry_features == [{"id": "delta"}]


def test_a_short_reaches_its_target():
    """Sold at 4000.00, stop 4002.00, target 3996.00: bought back there when the ask reaches it."""
    d = opened("short")
    pos = d.state.position
    assert pos is not None and (pos.stop, pos.target) == (D(4002), D(3996))
    d.quote(quote(2000, -409))  # ask 3996.01
    assert not d.trades
    d.quote(quote(2100, -450))  # past it: a resting order still gets its own price
    (trade,), _ = d.take()
    assert (trade.side, trade.exit_price, trade.net) == ("SHORT", D(3996), D(4))
    assert trade.exit_reason == "target hit" and trade.spread_cost == D("0.05")


@pytest.mark.parametrize(
    ("side", "bid", "price"), [("long", -500, "3995"), ("short", 500, "4005.1")]
)
def test_a_stop_that_is_jumped_over_fills_where_the_market_is(side, bid, price):
    d = opened(side)
    d.quote(quote(2000, bid))
    (trade,), _ = d.take()
    assert (trade.exit_price, trade.exit_reason) == (D(price), "stop loss hit")


def test_a_thin_book_is_taken_to_its_end():
    d = opened()
    d.quote(quote(2000, -200, bids=[(-200, 400), (-300, 100)]))
    (trade,), _ = d.take()
    # 0.4 at 3998, 0.1 at 3997 and the rest at the last price that could be seen
    assert trade.exit_price == D("3997.4") and trade.exit_reason == "stop loss hit (thin book)"
    d = desk(position_sizing={"method": "fixed_qty", "value": "2"})
    bar(d, 0, long_entry=True)
    d.quote(quote(1500, 0, asks=[(10, 1999)]))
    assert d.state.position is None and "does not hold this size" in d.notes[0].detail


def test_funding_is_taken_at_each_settlement():
    """09:00 to 17:00 UTC passes 12:00 and 16:00: twice 0.01 % of about 4000.05."""
    d = opened(settings={"funding_percent": "0.01"}, target=None)
    hours = 60 * 60_000
    for minute in range(1, 8 * 60):
        d.quote(quote(minute * 60_000, 0))
    pos = d.state.position
    assert pos is not None and pos.funding == 2 * D("0.400005")
    bar(d, 8 * hours, long_exit=True)
    d.quote(quote(8 * hours, 0))
    (trade,), _ = d.take()
    assert trade.exit_reason == "exit rules satisfied"
    assert trade.net == D("-0.1") - D("0.80001") and trade.unseen_ms > 0


@pytest.mark.parametrize(
    ("risk", "steps"),
    [
        ({"position_sizing": {"method": "fixed_qty", "value": "0.4567"}}, 456),
        # a tenth of 10,000 at 4000.10 an ounce
        ({"position_sizing": {"method": "percent_capital", "value": "10"}}, 249),
        # 1 % of 10,000 is 100, over a stop 2 away: 50 ounces, but the money allows 2.497
        ({"position_sizing": {"method": "risk_per_trade", "value": "1"}}, 2497),
        ({"position_sizing": {"method": "risk_per_trade", "value": "0.02"}}, 1000),
        (
            {
                "position_sizing": {"method": "fixed_qty", "value": "1"},
                "max_risk_per_trade": "0.5",
            },
            250,
        ),
    ],
)
def test_the_size_by_hand(risk, steps):
    pos = opened(**risk).state.position
    assert pos is not None and pos.qty == steps


def test_leverage_reserves_less_and_the_account_can_run_out():
    """100 at 10 times buys 0.249 oz with a margin of 99.60. A fall that leaves less than half of
    the margin closes it: 100 - 0.249 x 201 = 49.95."""
    d = opened(
        settings={"capital": "100", "leverage": 10},
        stop_loss={"method": "points", "value": "500"},
        position_sizing={"method": "percent_capital", "value": "1000"},
        target=None,
    )
    pos = d.state.position
    assert pos is not None and pos.qty == 249 and pos.margin == D("99.60249")
    d.quote(quote(2000, -20_000))
    assert d.state.position is not None
    d.quote(quote(3000, -20_200))
    (trade,), _ = d.take()
    assert trade.exit_reason.startswith("account too small")
    assert d.state.cash == 100 + trade.net > 0


def test_a_trailing_stop_follows_at_the_end_of_a_bar():
    trail = {"enabled": True, "method": "percent", "value": "0.05"}  # about 2.00
    d = opened(target=None, trailing_stop=trail)
    for at in range(4000, 24_000, 4000):
        d.quote(quote(at, 1000))  # 4010.00
    assert d.state.position is not None and d.state.position.stop == D("3998.10")
    bar(d, 60_000)
    assert d.state.position.stop == D("4008.00")  # 4010 less 2.005, up to a whole tick
    d.quote(quote(24_000, 1000))
    d.quote(quote(28_000, 799))
    (trade,), _ = d.take()
    assert (trade.exit_reason, trade.exit_price) == ("trailing stop hit", D("4007.99"))


# --- when nothing may happen ----------------------------------------------------------------------


def refused(d: Desk) -> tuple[str, str]:
    assert d.state.position is None and not d.trades
    return d.notes[-1].rule, d.notes[-1].detail


@pytest.mark.parametrize(
    ("settings", "risk", "rule"),
    [
        ({"max_qty": "0.5"}, {}, "MAX_ORDER_QTY"),
        ({"max_trade_loss": "1.99"}, {}, "MAX_TRADE_LOSS"),
        ({}, {"position_sizing": {"method": "fixed_qty", "value": "0.0004"}}, "SIZING"),
    ],
)
def test_the_risk_check_opens_nothing(settings, risk, rule):
    d = desk(settings, **risk)
    bar(d, 0, long_entry=True)
    d.quote(quote(1500, 0))
    assert refused(d)[0] == rule
    bar(d, 60_000, long_entry=True)  # the same reason is told once
    d.quote(quote(61_500, 0))
    assert len(d.notes) == 1 and d.state.cash == D(10_000)


def test_a_halt_stops_entries_but_never_an_exit():
    halt = ("GLOBAL_KILL_SWITCH", "the global kill switch is on")
    d = desk()
    bar(d, 0, halt, long_entry=True)
    d.quote(quote(1500, 0))
    assert refused(d) == ("GLOBAL_KILL_SWITCH", "entry refused: the global kill switch is on")
    d = opened()
    bar(d, 60_000, halt, long_exit=True)
    d.quote(quote(61_000, 0))
    assert d.state.position is None and d.trades[0].exit_reason == "exit rules satisfied"


def test_the_daily_loss_ends_the_day_and_not_the_next_one():
    d = opened(settings={"max_daily_loss": "2"})
    d.quote(quote(2000, -200))  # sold at 3998.00: 2.10 lost
    bar(d, 60_000, long_entry=True)
    d.quote(quote(61_500, 0))
    assert d.state.position is None and d.notes[-1].rule == "MAX_DAILY_LOSS"
    tomorrow = 15 * 60 * 60_000  # 00:00 UTC
    bar(d, tomorrow, long_entry=True)
    d.quote(quote(tomorrow + 1500, 0))
    assert d.state.position is not None


def test_old_data_gives_no_entry():
    d = desk()
    bar(d, 0, long_entry=True)
    d.quote(quote(10_500, 0))  # the feed came back too long after the bar
    assert refused(d) == ("DATA_QUALITY", "entry refused: the bar was known too late")
    d = desk({"latency_ms": 500})
    bar(d, 0, long_entry=True)
    d.quote(quote(1500, 0))
    d.quote(quote(20_000, 0))  # the book was lost while the order was on its way
    assert refused(d) == ("QUOTE", "entry refused: no proven price came in time")


def test_an_exit_waits_for_a_proven_price():
    d = opened()
    bar(d, 60_000, long_exit=True)
    d.quote(quote(600_000, -150))
    (trade,), _ = d.take()
    assert trade.exit_price == D("3998.5") and trade.unseen_ms == 598_500
    d = opened()
    d.quote(quote(600_000, -300))
    assert d.trades[0].exit_reason == "stop loss hit (after a gap in the data)"


def test_one_bar_is_decided_on_once_and_both_sides_mean_none():
    d = opened()
    d.quote(quote(2000, -200))
    bar(d, 0, long_entry=True)  # the same bar again, as after a restart
    d.quote(quote(2100, 0))
    assert d.state.position is None and len(d.trades) == 1
    bar(d, 60_000, long_entry=True, short_entry=True)
    d.quote(quote(61_500, 0))
    bar(d, 120_000, long_entry=True, time_exit=True)
    d.quote(quote(121_500, 0))
    assert d.state.position is None and not d.notes


def test_a_slow_check_changes_nothing():
    fast, slow = desk({"latency_ms": 200}), desk({"latency_ms": 200})
    coming = [quote(1500 + n * 100, n * 7 % 40) for n in range(30)]
    bar(fast, 0, long_entry=True)
    for q in coming:
        fast.quote(q)
    slow.bar_over(T)
    for q in coming:
        slow.quote(q)
    assert slow.state.position is None
    slow.answer(T, Decision(T, long_entry=True))
    assert slow.state == fast.state and fast.state.position is not None


def test_a_check_that_never_answers_is_given_up():
    d = opened()
    d.bar_over(T + 60_000)
    for n in range(1001):
        d.quote(quote(60_000 + n * 100, 0))
    assert "too long" in d.notes[0].detail and d.state.quote_ms == T + 60_000 + 999 * 100
    d.answer(T + 60_000, Decision(T + 60_000, long_exit=True))  # too late now
    assert d.state.pending is None


def test_a_restart_goes_on_where_it_was():
    """Stored after every price and read back: the same trades as without a restart."""
    prices = [quote(1500 + n * 300, (n * 37) % 500 - 260) for n in range(400)]

    def go(restart: bool) -> list:
        d, out = desk({"latency_ms": 250, "fee_percent": "0.05"}), []
        for n, q in enumerate(prices):
            if n % 20 == 0:
                bar(d, 1000 + n * 300, long_entry=n % 40 == 0, short_entry=n % 40 != 0)
            d.quote(q)
            trades, notes = d.take()
            out += [*trades, *notes]
            if restart:
                kept = State.model_validate_json(d.state.model_dump_json())
                d = Desk(d.spec, d.dsl, d.settings, kept)
        return out

    assert len(go(False)) > 5 and go(False) == go(True)
    with pytest.raises(ValidationError):
        other = replace(MOCK_INSTRUMENT, tick_size=D("0.1"))
        Desk(other, strategy(), Settings(), desk().state)


def test_what_cannot_be_traded_is_refused():
    steps = {"steps": [{"method": "rr", "value": "1", "close_percent": "50"}]}
    raw = strategy().model_dump(mode="json", exclude_none=True)
    raw["risk"]["partial_exits"] = steps
    with pytest.raises(ValidationError, match="partial"):
        refuse(StrategyDSL.model_validate(raw))
    refuse(strategy())


def test_stopping_closes_at_the_next_price():
    d = opened()
    d.close("closed because the run was stopped")
    assert not d.done
    bar(d, 60_000, long_entry=True)
    d.quote(quote(61_000, 5))
    assert d.done and d.trades[0].exit_reason == "closed because the run was stopped"
    bar(d, 120_000, long_entry=True)
    d.quote(quote(121_500, 0))
    assert d.state.position is None


def test_the_report_by_hand():
    def trade(net, side="LONG", why="target hit"):
        net = D(net)
        return SimpleNamespace(
            side=side, exit_reason=why, gross=net + 1, fees=D(1), funding=D(0), net=net,
            spread_cost=D("0.5"), slippage_cost=D("0.25"), entry_ms=T, exit_ms=T + 60_000,
        )  # fmt: skip

    seen = runs.report([trade(100), trade(-50, "SHORT", "stop loss hit"), trade(30)], D(1000))
    assert (seen["net_pnl"], seen["gross_pnl"], seen["total_costs"]) == (80, 83, 3)
    assert (seen["final_equity"], seen["net_return"]) == (1080, D("0.08"))
    assert seen["max_drawdown"] == D("0.045455")  # 1100 to 1050
    assert (seen["win_rate"], seen["profit_factor"]) == (D("0.666667"), D("2.6"))
    assert (seen["won"], seen["held_seconds"], seen["spread_cost"]) == (2, 180, D("1.5"))
    assert [(r["side"], r["trades"], r["net"]) for r in seen["by_side"]] == [
        ("LONG", 2, 130),
        ("SHORT", 1, -50),
    ]
    empty = runs.report([], D(1000))
    assert empty["win_rate"] is None and empty["max_drawdown"] == 0


# --- the feed, the database and the backtest ------------------------------------------------------

LIVELY = {
    "position_sizing": {"method": "fixed_qty", "value": "0.5"},
    "stop_loss": {"method": "points", "value": "0.4"},
    "target": {"method": "points", "value": "0.4"},
}


@pytest.fixture
def owner(client, db) -> SimpleNamespace:
    user = User(email="flow@example.com", password_hash="x", role="owner")
    db.add(user)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    raw = strategy(**LIVELY).model_dump(mode="json", exclude_none=True)
    raw["entry"]["conditions"] = [flow("delta", ">", "0")]
    raw["short_entry"]["conditions"] = [flow("delta", "<", "0")]
    return SimpleNamespace(id=user.id, headers=headers, version=saved(client, headers, raw).version)


def rows(db, table, run_id) -> list[dict]:
    db.expire_all()
    found_rows = db.scalars(select(table).where(table.run_id == run_id).order_by(table.seq))
    return [
        {c.name: getattr(r, c.name) for c in table.__table__.columns if c.name != "run_id"}
        for r in found_rows
    ]


async def test_a_live_run_equals_a_backtest_of_the_same_time(
    session_factory, db, owner, tmp_path, monkeypatch
):
    """The exit of phase 12: the same trades, refusals and figures, whichever way they came."""
    service = orderflow_service.OrderFlowService()
    service.sessions = session_factory
    venue = Venue(seed=11)
    collector = service.collector = _collector(venue)
    collector.on_minute, collector.on_book = service._minutes_over, service._book_changed
    collector._check_seconds = 0.05
    rec = _recorder(collector, session_factory, tmp_path)
    chosen = runs.watched(db, owner.version)
    settings, begun = Settings(max_daily_loss=None), {}

    def done() -> bool:
        if not begun and collector.instrument is not None and collector.read_ms:
            run = runs.create(
                db, owner.id, chosen, MOCK_INSTRUMENT, settings, kind="paper", from_ms=venue.now
            )
            service.paper.add(run.id, owner.id, chosen, Desk(MOCK_INSTRUMENT, chosen.dsl, settings))
            begun.update(id=run.id, at=venue.now)
        if not begun or venue.now < begun["at"] + 25 * MINUTE:
            return False
        collector.sink = None
        begun["end"] = venue.now
        return True

    await _run(collector, done, rec)
    await service.paper.settle()
    await rec.finish("the feed was stopped")
    live = service.paper.live[begun["id"]]
    live.desk.finish()
    await service.paper._save(live)
    trades, notes = rows(db, OfRunTrade, begun["id"]), rows(db, OfRunNote, begun["id"])
    assert len(trades) >= 5 and {t["side"] for t in trades} == {"LONG", "SHORT"}
    assert all(t["entry_features"] and t["exit_features"] for t in trades)

    prints = []
    for _ in range(2):
        again = runs.create(
            db, owner.id, chosen, MOCK_INSTRUMENT, settings, kind="backtest",
            from_ms=begun["at"], to_ms=begun["end"],
        )  # fmt: skip
        backtest.execute(session_factory, tmp_path, again.id)
        db.expire_all()
        assert (again.status, again.message) == ("ended", "")
        assert rows(db, OfRunTrade, again.id) == trades
        assert rows(db, OfRunNote, again.id) == notes
        prints.append(again.result["fingerprint"])
        assert again.result["unrecorded_seconds"] == 0
    assert prints[0] == prints[1]


async def test_a_backtest_respects_what_was_not_recorded(session_factory, db, owner, tmp_path):
    await record(session_factory, tmp_path, Venue(), lambda c: c.flow.count > 4000)
    later = Venue(begin=BEGIN + 30 * MINUTE, first_trade=9000)
    await record(session_factory, tmp_path, later, lambda c: c.flow.count > 4000)
    parts = found(db, tmp_path)
    (first, second) = [span for part in parts for span in part.spans()]
    chosen = runs.watched(db, owner.version)
    run = runs.create(
        db, owner.id, chosen, MOCK_INSTRUMENT, Settings(), kind="backtest",
        from_ms=first[0], to_ms=second[1],
    )  # fmt: skip
    backtest.execute(session_factory, tmp_path, run.id)
    db.expire_all()
    assert run.status == "ended", run.message
    hole = second[0] - first[1]
    assert run.result["unrecorded_seconds"] == hole // 1000 and len(run.result["gaps"]) == 1
    for trade in rows(db, OfRunTrade, run.id):
        assert not first[1] < trade["entry_ms"] < second[0]
        assert not first[1] < trade["exit_ms"] < second[0]
        over = trade["entry_ms"] <= first[1] and trade["exit_ms"] >= second[0]
        assert trade["unseen_ms"] >= hole if over else trade["unseen_ms"] == 0

    for folder in tmp_path.iterdir():
        shutil.rmtree(folder)
    gone = runs.create(
        db, owner.id, chosen, MOCK_INSTRUMENT, Settings(), kind="backtest",
        from_ms=first[0], to_ms=second[1],
    )  # fmt: skip
    backtest.execute(session_factory, tmp_path, gone.id)
    db.expire_all()
    assert gone.status == "ended" and gone.result["unrecorded_seconds"] > 0
    assert rows(db, OfRunTrade, gone.id) == []


async def test_the_kill_switch_a_broken_check_and_a_restart(session_factory, db, owner, caplog):
    set_on = SystemControl(key=GLOBAL_KILL_KEY, value="on", updated_at=datetime.now(UTC))
    db.add(set_on)
    db.commit()
    paper = runs.PaperRuns(session_factory)
    chosen = runs.watched(db, owner.version)
    run = runs.create(db, owner.id, chosen, MOCK_INSTRUMENT, Settings(), kind="paper", from_ms=T)
    cut = runs.create(
        db, owner.id, chosen, MOCK_INSTRUMENT, Settings(), kind="backtest", from_ms=T, to_ms=T + 1
    )
    live_desk = Desk(MOCK_INSTRUMENT, chosen.dsl, Settings())
    paper.add(run.id, owner.id, chosen, live_desk)

    class Yes:
        end_ms = T

        def decide(self, dsl, session):
            return Decision(T, long_entry=True)

    live_desk.bar_over(T)
    await paper._check(paper.live[run.id], Yes())
    (note,) = rows(db, OfRunNote, run.id)
    assert note["rule"] == "GLOBAL_KILL_SWITCH" and live_desk.state.pending is None

    class Broken(Yes):
        def decide(self, dsl, session):
            raise RuntimeError("no figures (test)")

    live_desk.bar_over(T)
    await paper._check(paper.live[run.id], Broken())
    assert paper.live[run.id].problem and "no figures (test)" in caplog.text
    live_desk.quote(quote(1500, 0))  # the desk goes on

    after = runs.PaperRuns(session_factory)
    after.resume(db)
    assert after.live[run.id].desk.state.checked_ms == T
    db.expire_all()
    assert (cut.status, cut.message) == ("failed", "the server was restarted")


async def test_records_wait_until_the_database_answers(session_factory, db, owner):
    paper = runs.PaperRuns(session_factory)
    chosen = runs.watched(db, owner.version)
    run = runs.create(db, owner.id, chosen, MOCK_INSTRUMENT, Settings(), kind="paper", from_ms=T)
    d = opened()
    paper.add(run.id, owner.id, chosen, d)
    d.quote(quote(2000, -200))

    def broken():
        raise RuntimeError("no database (test)")

    paper._sessions = broken
    await paper._save(paper.live[run.id])
    assert paper.live[run.id].problem and rows(db, OfRunTrade, run.id) == []
    paper._sessions = session_factory
    await paper.stop(run.id)
    assert len(rows(db, OfRunTrade, run.id)) == 1 and not paper.live
    db.expire_all()
    assert run.status == "ended"


# --- the routes -----------------------------------------------------------------------------------

URL = "/api/v1/orderflow/runs"


async def test_the_routes(session_factory, db, client, owner, tmp_path, monkeypatch):
    service = orderflow_service.OrderFlowService()
    service.sessions = session_factory
    monkeypatch.setattr(orderflow_service, "_service", service)
    monkeypatch.setattr(get_settings(), "orderflow_data_dir", str(tmp_path))
    member = User(email="m@example.com", password_hash="x", role="member")
    db.add(member)
    db.commit()
    other = {"Authorization": f"Bearer {create_access_token(member.id)}"}
    gold = MOCK_INSTRUMENT.instrument_id
    body = {"kind": "paper", "instrument_id": gold, "version_id": owner.version}
    assert client.get(URL).status_code == 401 and client.post(URL, json=body).status_code == 401
    assert client.post(URL, json=body, headers=other).status_code == 404  # not their strategy
    assert client.post(URL, json=body, headers=owner.headers).status_code == 404  # no feed

    folder = tmp_path / "raw"
    await record(session_factory, folder, Venue(), lambda c: c.flow.count > 4000)
    collector = service.collector = _collector(Venue())
    collector.instrument = MOCK_INSTRUMENT
    bad = body | {"settings": {"capital": "1"}}
    assert client.post(URL, json=bad, headers=owner.headers).status_code == 422
    made = client.post(URL, json=body, headers=owner.headers)
    assert made.status_code == 200, made.text
    run = made.json()
    assert (run["status"], run["kind"], run["live"]["position"]) == ("running", "paper", None)
    assert run["strategy"]["name"] == "Flow" and run["report"]["win_rate"] is None
    one = f"{URL}/{run['id']}"
    for call in (client.get, client.delete):
        assert call(one, headers=other).status_code == 404
    assert client.post(f"{one}/stop", headers=other).status_code == 404
    assert client.get(URL, headers=other).json()["runs"] == []
    listed = client.get(URL, headers=owner.headers).json()
    assert [r["id"] for r in listed["runs"]] == [run["id"]]
    assert listed["defaults"]["fee_percent"] == "0.05"
    for _ in range(2):
        assert client.post(URL, json=body, headers=owner.headers).status_code == 200
    assert client.post(URL, json=body, headers=owner.headers).status_code == 422  # three at most
    assert client.post(f"{one}/stop", headers=owner.headers).json()["status"] == "ended"

    launched = []

    async def here(run_id: str) -> None:
        launched.append(run_id)

    monkeypatch.setattr(service.backtests, "start", here)
    span = found(db, folder)[0].spans()[0]

    def at(ms: int) -> str:
        return datetime.fromtimestamp(ms / 1000, UTC).isoformat()

    test = body | {"kind": "backtest", "from": at(span[0] - HOUR), "to": at(span[1] + HOUR)}
    assert (
        client.post(URL, json=body | {"kind": "backtest"}, headers=owner.headers).status_code == 422
    )
    nowhere = test | {"from": at(span[0] - 9 * HOUR), "to": at(span[0] - 8 * HOUR)}
    assert client.post(URL, json=nowhere, headers=owner.headers).status_code == 404
    begun = client.post(URL, json=test, headers=owner.headers).json()
    assert (
        launched == [begun["id"]] and begun["from"][:19] == at(span[0])[:19]
    )  # cut to what is there
    backtest.execute(session_factory, folder, begun["id"])
    db.expire_all()
    done = client.get(f"{URL}/{begun['id']}", headers=owner.headers).json()
    assert done["status"] == "ended" and done["trades"] == len(done["trade_list"]) > 0
    assert D(done["net"]) == sum(D(t["net"]) for t in done["trade_list"])
    trade = client.get(f"{URL}/{begun['id']}/trades/1", headers=owner.headers).json()
    names = {f["id"] for f in trade["entry_features"]}
    assert {"rules_entry", "delta", "book_10", "price_close"} <= names
    assert client.get(f"{URL}/{begun['id']}/trades/999", headers=owner.headers).status_code == 404

    second = client.post(URL, json=test, headers=owner.headers).json()
    stopped = client.post(f"{URL}/{second['id']}/stop", headers=owner.headers).json()
    assert stopped["status"] == "cancelled"
    backtest.execute(session_factory, folder, second["id"])  # it does not start any more
    db.expire_all()
    assert db.get(OfRun, second["id"]).status == "cancelled"
    assert client.delete(f"{URL}/{begun['id']}", headers=owner.headers).json() == {"deleted": True}
    db.expire_all()
    assert not rows(db, OfRunTrade, begun["id"]) and db.get(OfRun, begun["id"]) is None


async def test_a_cancelled_backtest_ends_early(session_factory, db, owner, tmp_path, monkeypatch):
    await record(session_factory, tmp_path, Venue(), lambda c: c.flow.count > 4000)
    span = found(db, tmp_path)[0].spans()[0]
    run = runs.create(
        db, owner.id, runs.watched(db, owner.version), MOCK_INSTRUMENT, Settings(),
        kind="backtest", from_ms=span[0], to_ms=span[1],
    )  # fmt: skip
    monkeypatch.setattr(backtest, "BEAT_SECONDS", 0)
    beats, played = [], backtest.play

    def play(d, parts, session, start, end, beat):
        def told(at: int) -> None:
            beat(at)
            beats.append(at)
            if len(beats) == 3:
                with session_factory() as other:
                    other.get(OfRun, run.id).status = "cancelled"
                    other.commit()

        return played(d, parts, session, start, end, told)

    monkeypatch.setattr(backtest, "play", play)
    backtest.execute(session_factory, tmp_path, run.id)
    db.expire_all()
    assert run.status == "cancelled" and run.done_ms and len(beats) == 3
    assert rows(db, OfRunTrade, run.id) == []


async def test_a_backtest_process_that_dies_is_told(session_factory, db, owner, monkeypatch):
    run = runs.create(
        db, owner.id, runs.watched(db, owner.version), MOCK_INSTRUMENT, Settings(),
        kind="backtest", from_ms=T, to_ms=T + 1,
    )  # fmt: skip
    codes = iter([None, 1])
    process = SimpleNamespace(poll=lambda: next(codes), terminate=lambda: None)
    monkeypatch.setattr(backtest, "launch", lambda _: process)
    runner = backtest.Runner(session_factory)
    await runner.start(run.id)
    with pytest.raises(ValidationError):
        runner.check_room()
    while runner.busy:
        await asyncio.sleep(0.01)
    db.expire_all()
    assert run.status == "failed" and "unexpectedly" in run.message
    runner.check_room()


def test_the_figures_kept_exist():
    from app.orderflow import summary
    from tests.test_orderflow_rules import FIVE, T0, facts

    names = {f.id for f in summary.build(facts(FIVE), "1m", T0 + 5 * MINUTE)}
    assert set(signals.KEPT) <= names
    chosen = Watched("v", 1, "x", strategy())
    found_now = signals.decide(chosen.dsl, facts(FIVE), T0 + 5 * MINUTE, holding=True)
    kept = {f["id"] for f in found_now.features}
    assert {"rules_entry", *signals.KEPT} <= kept


def test_the_ai_review_reads_the_report_and_nothing_else(client, db, owner, fake):  # noqa: F811
    run = runs.create(
        db, owner.id, runs.watched(db, owner.version), MOCK_INSTRUMENT, Settings(),
        kind="paper", from_ms=T,
    )  # fmt: skip
    url = f"{URL}/{run.id}/review"
    good = GOOD | {
        "observation": "The one trade lost 2.10 USDT and was stopped out.",
        "supporting_evidence": [{"text": "It lost 2.10 USDT.", "facts": ["net", "trade_1"]}],
        "conflicting_evidence": [],
        "uncertainty": "One trade proves nothing.",
        "possible_interpretation": "The stop may be close.",
        "research_ideas": [],
    }
    provider = fake([wrapped(good), wrapped(good | {"observation": "It lost 3.33 USDT."})] * 2)
    _connect(client, owner.headers)
    assert client.post(url, json={}, headers=owner.headers).status_code == 409  # nothing to read
    assert not provider.requests
    d = opened()
    d.quote(quote(2000, -200))
    trades, notes = d.take()
    runs.store(db, run.id, trades, notes, d.state)
    db.commit()
    seen = client.post(url, json={"question": "Why?"}, headers=owner.headers).json()
    assert seen["outcome"] == "shown", seen
    sent = provider.requests[0]
    assert "paper trades" in sent.system and "Why?" in sent.messages[0].content
    assert "stopped out" in sent.messages[0].content and "stop loss" not in sent.messages[0].content
    names = {f["id"] for f in seen["facts"]}
    assert {"trades", "net", "side_long", "exit_1", "trade_1"} <= names
    refused = client.post(url, json={}, headers=owner.headers).json()
    assert refused["outcome"] == "shown" and refused["attempts"] == 2  # the wrong number was caught
