"""Equity is capital + realized + unrealized - open entry costs at every point, for the backtest and
the paper account (D70). Opening a position never moves equity by its notional or its margin."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.backtest.costs import IN_EQUITY_INTRADAY_V1
from app.backtest.simulator import SimConfig, _Book, simulate
from app.core.valuation import OpenValue, account_equity
from app.db.models import CashLedger, Execution, Instrument, Order, Position, User
from app.fno.costs import fno_cost_model
from app.fno.margin import MarginModel
from app.paper.engine import EngineState, advance
from app.paper.risk import RiskLimits
from app.paper.service import account_view, create_account
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

ZERO = Decimal("0")
DAY = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)
STEP = timedelta(minutes=15)
MODEL = MarginModel(
    model_id="in_fno_margin_v1",
    rates_as_of="2026-11-25",
    rates_status="RATES_TO_REVIEW",
    caveat="test model",
    default_pct=Decimal("0.10"),
    pct_by_underlying={"NIFTY": Decimal("0.10")},
)
LONG_ENTRY = {
    "type": "group",
    "op": "AND",
    "conditions": [
        {"type": "compare", "left": "close", "op": ">", "right": {"const": "100.5"}},
        {"type": "compare", "left": "close", "op": "<", "right": {"const": "103"}},
    ],
}
LONG_EXIT = {
    "type": "group",
    "op": "AND",
    "conditions": [{"type": "compare", "left": "close", "op": ">", "right": {"const": "103.5"}}],
}
SHORT_ENTRY = {
    "type": "group",
    "op": "AND",
    "conditions": [
        {"type": "compare", "left": "close", "op": "<", "right": {"const": "98.5"}},
        {"type": "compare", "left": "close", "op": ">", "right": {"const": "95"}},
    ],
}
SHORT_EXIT = {
    "type": "group",
    "op": "AND",
    "conditions": [{"type": "compare", "left": "close", "op": ">", "right": {"const": "99"}}],
}
LONG_PATH = [100, 101, 102, 104, 99, 98, 97, 96]
SHORT_PATH = [100, 99, 98, 96, 97, 101, 103, 104]


def _dsl(
    version: str,
    entry: dict,
    exit_: dict,
    short_entry: dict | None = None,
    short_exit: dict | None = None,
):
    body = {
        "dsl_schema_version": version,
        "meta": {"name": "equity"},
        "context": {"timeframe": "15m"},
        "entry": entry,
        "exit": exit_,
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "50"},
            "stop_loss": {"method": "percent", "value": "50"},
        },
    }
    if short_entry is not None:
        body["short_entry"] = short_entry
        body["short_exit"] = short_exit
    return StrategyDSL.model_validate(body)


def _bars(closes: list[int]) -> list[Bar]:
    bars: list[Bar] = []
    previous = Decimal(closes[0])
    for i, value in enumerate(closes):
        close = Decimal(value)
        opened = previous
        bars.append(
            Bar(
                ts=DAY + STEP * i,
                open=opened,
                high=max(opened, close) + Decimal("0.1"),
                low=min(opened, close) - Decimal("0.1"),
                close=close,
                volume=Decimal("1"),
            )
        )
        previous = close
    return bars


def _cfg(*, margin: bool, cost_model=None, segment: str = "FUT", product: str = "NRML"):
    return SimConfig(
        initial_capital=Decimal("1000000"),
        slippage_bps=Decimal("0"),
        lot_size=50,
        tick_size=Decimal("0.05"),
        cost_model=cost_model or fno_cost_model("FUT"),
        segment=segment,
        product=product,
        underlying="NIFTY",
        margin_model=MODEL if margin else None,
        expiry_date=date(2027, 1, 28),
    )


def _assert_equity_invariant(result, bars: list[Bar], cfg: SimConfig) -> int:
    """Every equity point equals capital + realized + (unrealized - entry costs of open legs).
    Returns the number of points taken while a position was open."""
    close_at = {b.ts: b.close for b in bars}
    open_points = 0
    for ts, equity in result.equity:
        price = close_at[ts]
        realized = sum((t.net_pnl for t in result.trades if t.exit_ts <= ts), ZERO)
        open_terms = ZERO
        for t in result.trades:
            if t.entry_ts <= ts < t.exit_ts:
                open_points += 1
                sign = -1 if t.side == "SHORT" else 1
                entry_side = "SELL" if t.side == "SHORT" else "BUY"
                entry_cost = cfg.cost_model.leg(entry_side, t.entry_value).total
                open_terms += sign * (price - t.entry_price) * t.qty - entry_cost
        assert equity == cfg.initial_capital + realized + open_terms, (ts, equity)
    return open_points


def test_simulator_long_fut_margin_equity_is_capital_plus_pnl_minus_costs():
    bars = _bars(LONG_PATH)
    cfg = _cfg(margin=True)
    result = simulate(_dsl("1.1", LONG_ENTRY, LONG_EXIT), bars, cfg)
    assert len(result.trades) == 1 and result.trades[0].side == "LONG"
    assert _assert_equity_invariant(result, bars, cfg) >= 1


def test_simulator_short_fut_margin_equity_is_capital_plus_pnl_minus_costs():
    bars = _bars(SHORT_PATH)
    cfg = _cfg(margin=True)
    result = simulate(_dsl("1.1", LONG_ENTRY, LONG_EXIT, SHORT_ENTRY, SHORT_EXIT), bars, cfg)
    assert len(result.trades) == 1 and result.trades[0].side == "SHORT"
    assert _assert_equity_invariant(result, bars, cfg) >= 1


def test_simulator_long_equity_notional_equity_is_capital_plus_pnl_minus_costs():
    bars = _bars(LONG_PATH)
    cfg = _cfg(margin=False, cost_model=IN_EQUITY_INTRADAY_V1, segment="EQ", product="MIS")
    result = simulate(_dsl("1.1", LONG_ENTRY, LONG_EXIT), bars, cfg)
    assert len(result.trades) == 1
    assert _assert_equity_invariant(result, bars, cfg) >= 1


def test_simulator_short_equity_notional_equity_is_capital_plus_pnl_minus_costs():
    bars = _bars(SHORT_PATH)
    cfg = _cfg(margin=False, cost_model=IN_EQUITY_INTRADAY_V1, segment="EQ", product="MIS")
    result = simulate(_dsl("1.1", LONG_ENTRY, LONG_EXIT, SHORT_ENTRY, SHORT_EXIT), bars, cfg)
    assert len(result.trades) == 1 and result.trades[0].side == "SHORT"
    assert _assert_equity_invariant(result, bars, cfg) >= 1


def _bar(price: Decimal) -> Bar:
    return Bar(ts=DAY, open=price, high=price, low=price, close=price, volume=Decimal("1"))


def test_opening_a_long_futures_position_costs_only_entry_costs():
    cm = fno_cost_model("FUT")
    book = _Book(Decimal("1000000"), cm)
    book.open_margin(
        _bar(Decimal("100")),
        0,
        50,
        Decimal("100"),
        Decimal("95"),
        None,
        margin=Decimal("50000"),
        instrument_id="FUT",
    )
    assert book.equity(Decimal("100")) == Decimal("1000000") - cm.leg("BUY", Decimal("5000")).total


def test_opening_a_short_futures_position_costs_only_entry_costs():
    cm = fno_cost_model("FUT")
    book = _Book(Decimal("1000000"), cm)
    book.open_short(
        _bar(Decimal("100")),
        0,
        50,
        Decimal("100"),
        Decimal("105"),
        None,
        margin=Decimal("50000"),
        instrument_id="FUT",
    )
    assert book.equity(Decimal("100")) == Decimal("1000000") - cm.leg("SELL", Decimal("5000")).total


def test_opening_a_long_call_with_premium_margin_costs_only_entry_costs():
    cm = fno_cost_model("OPT")
    book = _Book(Decimal("1000000"), cm)
    premium = Decimal("120")
    book.open_margin(
        _bar(premium),
        0,
        50,
        premium,
        premium * Decimal("0.5"),
        None,
        margin=premium * 50,
        instrument_id="CE",
    )
    assert book.equity(premium) == Decimal("1000000") - cm.leg("BUY", premium * 50).total
    # A premium move adds the unrealized P&L, not the premium itself.
    assert book.equity(premium + 2) == Decimal("1000000") - cm.leg("BUY", premium * 50).total + 100


def test_simulator_and_paper_agree_on_equity_with_an_open_margin_position():
    bars = _bars([100, 101, 103, 105, 104, 106])
    dsl = _dsl("1.1", {"type": "group", "op": "AND", "conditions": [
        {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}]},
        {"type": "group", "op": "AND", "conditions": [
            {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}]})
    cfg = _cfg(margin=True)
    sim = simulate(dsl, bars, cfg)
    state = EngineState()
    out = advance(
        dsl, bars, state, cfg, RiskLimits(False, 1000, Decimal("1000000"), 10, 0),
        Decimal("1000000"), bars[0].ts,
    )
    position = state.position
    assert position is not None and position.side == "LONG"
    paper_equity = account_equity(
        out.cash,
        [OpenValue(position.qty, position.entry_price, bars[-2].close, position.margin)],
    )
    assert paper_equity == dict(sim.equity)[bars[-2].ts]


def test_paper_account_view_counts_blocked_margin_not_notional(db: Session):
    user = User(email="equity@test.local", password_hash="x")
    db.add(user)
    db.commit()
    account = create_account(db, user, name="equity", capital=Decimal("1000000"))
    instrument = Instrument(
        symbol="NIFTY-FUT-2026-11-19",
        exchange="NSE",
        segment="FUT",
        name="NIFTY futures",
        lot_size=50,
        tick_size=Decimal("0.05"),
        underlying_symbol="NIFTY",
        expiry_date=date(2026, 11, 19),
        data_source="nse_bhavcopy",
        active=True,
    )
    db.add(instrument)
    db.flush()
    now = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)
    order = Order(
        account_id=account.id,
        instrument_id=instrument.id,
        side="BUY",
        qty=50,
        status="FILLED",
        decided_ts=now,
        idempotency_key="equity-test-1",
    )
    db.add(order)
    db.flush()
    db.add(
        Execution(
            order_id=order.id,
            account_id=account.id,
            instrument_id=instrument.id,
            side="BUY",
            qty=50,
            margin=Decimal("117177.50"),
            cash_model="margin",
            price=Decimal("23435.50"),
            fee=Decimal("76.08"),
            ts_utc=now,
        )
    )
    db.add(Position(account_id=account.id, instrument_id=instrument.id, net_qty=50,
                    avg_price=Decimal("23435.50"), realized_pnl=ZERO))
    db.add_all(
        [
            CashLedger(account_id=account.id, entry_type="MARGIN_BLOCK",
                       amount=Decimal("-117177.50"), balance_after=Decimal("882822.50"),
                       ts_utc=now),
            CashLedger(account_id=account.id, entry_type="FEE", amount=Decimal("-76.08"),
                       balance_after=Decimal("882746.42"), ts_utc=now),
        ]
    )
    db.commit()

    view = account_view(db, user, account.id)

    # Cash 882,746.42 + blocked margin 117,177.50 + unrealized 0 = capital - fee.
    assert view["equity"] == "999923.92"
    assert view["positions"][0]["blocked_margin"] == "117177.50"
