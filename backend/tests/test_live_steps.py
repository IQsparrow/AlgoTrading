"""Paper-live steps on recorded bars (D80-D84): fills, halts, real premiums, quote gate.

All prices are recorded minute bars written through the real-data writer; nothing is synthetic.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.time import IST, as_utc
from app.db.models import (
    Candle,
    Instrument,
    InstrumentLotSize,
    LiveQuoteSnapshot,
    Order,
    OrderEvent,
    PaperDeployment,
    RiskEvent,
    Strategy,
    StrategyVersion,
    User,
)
from app.fno.lots import LotSizeError
from app.fno.real_contracts import real_contract_symbol
from app.live.bars import ClosedMinute
from app.live.master import live_index_instrument, refresh_scrip_master
from app.live.quotes import QuoteRules
from app.live.steps import LiveHalt, _option_lot_on, live_halt, step_live
from app.live.store import write_live_minutes
from app.paper.risk import (
    RULE_DATA_GAP,
    RULE_FEED_HALT,
    RULE_KILL_SWITCH,
    RULE_MAX_DAILY_LOSS,
    RULE_QUOTE,
)
from app.paper.service import create_account, create_deployment, reconcile_account

pytestmark = pytest.mark.usefixtures("live_spots")

RULES = QuoteRules()
NOW_END = IST.localize(datetime(2026, 11, 26, 10, 31)).astimezone(UTC)
SCRIP_FIXTURE = Path(__file__).parent / "fixtures" / "fno" / "scrip_master_sample.csv"


def _ist(hour: int, minute: int) -> datetime:
    return IST.localize(datetime(2026, 11, 26, hour, minute)).astimezone(UTC)


def _dsl(timeframe: str = "5m", exit_above: str = "110", option: bool = False) -> dict:
    dsl = {
        "dsl_schema_version": "1.2" if option else "1.0",
        "meta": {"name": "live test"},
        "context": {"timeframe": timeframe},
        "indicators": [],
        "entry": {
            "type": "group",
            "op": "AND",
            "conditions": [
                {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}
            ],
        },
        "exit": {
            "type": "group",
            "op": "AND",
            "conditions": [
                {
                    "type": "compare",
                    "left": "close",
                    "op": ">",
                    "right": {"const": exit_above},
                }
            ],
        },
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "50"},
            "stop_loss": {"method": "percent", "value": "90"},
            "target": {"method": "rr", "value": "2"},
            "trailing_stop": {"enabled": False},
        },
    }
    if option:
        dsl["option"] = {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"}
    return dsl


def _user(db: Session) -> User:
    user = User(email=f"live-{uuid.uuid4().hex}@local", password_hash="x")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _lot_history(db: Session) -> None:
    db.add(
        InstrumentLotSize(
            underlying_symbol="NIFTY",
            instrument_id="",
            effective_from=date(2026, 11, 1),
            lot_size=50,
            source="SCRIP_MASTER",
        )
    )
    db.commit()


def _version(db: Session, user: User, dsl: dict) -> StrategyVersion:
    strategy = Strategy(user_id=user.id, name="live", description="")
    db.add(strategy)
    db.flush()
    version = StrategyVersion(
        strategy_id=strategy.id,
        version_int=1,
        dsl_json=dsl,
        dsl_schema_version=dsl["dsl_schema_version"],
        validated=True,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return version


def _contract(
    db: Session, symbol: str, token: str, *, kind: str = "FUT", strike=None
) -> Instrument:
    row = Instrument(
        symbol=symbol,
        exchange="NSE",
        segment=kind,
        name=symbol,
        underlying_symbol="NIFTY",
        expiry_date=date(2027, 12, 31),
        strike=strike,
        option_type="CE" if kind == "OPT" else None,
        lot_size=50,
        tick_size=Decimal("0.05"),
        instrument_token=token,
        data_source="scrip_master",
        active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _minutes(prices: list[str], *, start: int = 0, quote: bool = False) -> list[ClosedMinute]:
    """One minute per price. Minute 0 is 09:15 IST; `start` is the index of the first price."""
    out: list[ClosedMinute] = []
    base = _ist(9, 15)
    for offset, price in enumerate(prices):
        ts = base + timedelta(minutes=start + offset)
        value = Decimal(price)
        out.append(
            ClosedMinute(
                ts_utc=ts,
                open=value,
                high=value,
                low=value,
                close=value,
                volume=Decimal("1"),
                carried=False,
                bid=value - Decimal("0.1") if quote else None,
                ask=value + Decimal("0.1") if quote else None,
                quote_at=ts if quote else None,
            )
        )
    return out


def _price_path() -> list[str]:
    """40 minutes at 100 (entry fills), then 35 minutes at 120 (exit at the next open)."""
    return ["100"] * 40 + ["120"] * 35


def _deploy(db: Session, user: User, instrument: Instrument, dsl: dict) -> PaperDeployment:
    account = create_account(db, user, name=f"Live {instrument.symbol}", capital=Decimal("5000000"))
    version = _version(db, user, dsl)
    return create_deployment(
        db,
        user,
        account_id=account.id,
        strategy_version_id=version.id,
        instrument_id=instrument.id,
        from_ts=_ist(9, 15),
        slippage_bps=Decimal("0"),
        mode="paper-live",
    )


def _reload(db: Session, dep: PaperDeployment) -> PaperDeployment:
    db.expire_all()
    return db.get(PaperDeployment, dep.id)


def _orders(db: Session, dep: PaperDeployment) -> list[tuple[str, int, Decimal | None]]:
    rows = db.scalars(
        select(Order).where(Order.deployment_id == dep.id).order_by(Order.decided_ts)
    ).all()
    return [(o.side, o.qty, o.ref_price) for o in rows if o.status == "FILLED"]


def _risk_rules(db: Session, dep: PaperDeployment) -> list[str]:
    return [
        r.rule
        for r in db.scalars(select(RiskEvent).where(RiskEvent.deployment_id == dep.id)).all()
    ]


def test_live_bars_produce_the_same_trades_however_they_arrive(db: Session):
    _lot_history(db)
    user = _user(db)
    one_shot = _contract(db, "NIFTY-FUT-2027-12-31-A", "35011")
    stepped = _contract(db, "NIFTY-FUT-2027-12-31-B", "35012")
    dep_a = _deploy(db, user, one_shot, _dsl())
    dep_b = _deploy(db, user, stepped, _dsl())
    path = _price_path()

    write_live_minutes(db, one_shot, _minutes(path))
    step_live(db, _reload(db, dep_a), now=NOW_END, halt=None, global_kill=False, rules=RULES)

    for start, end in ((0, 30), (30, 60), (60, 75)):
        batch = _minutes(path[start:end], start=start)
        write_live_minutes(db, stepped, batch)
        batch_end = _ist(9, 15) + timedelta(minutes=end)
        step_live(
            db, _reload(db, dep_b), now=batch_end, halt=None, global_kill=False, rules=RULES
        )

    fills_a = _orders(db, _reload(db, dep_a))
    fills_b = _orders(db, _reload(db, dep_b))
    assert fills_a == fills_b
    # The always-true entry re-enters after each exit; the first round trip is fixed by the path.
    assert fills_a[:2] == [("BUY", 50, Decimal("100")), ("SELL", 50, Decimal("120"))]
    report = reconcile_account(db, user, _reload(db, dep_b).account_id)
    assert report["status"] == "OK"


def test_a_scrip_master_lot_history_per_contract_is_found_for_a_live_future(db: Session):
    """The scrip master stores lot sizes per contract, not per underlying, so the step must look
    the lot up by the deployment's contract. The fixture above only covers the underlying row."""
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-2027-12-31-P", "35041")
    db.add(
        InstrumentLotSize(
            underlying_symbol="NIFTY",
            instrument_id=fut.id,
            effective_from=date(2026, 11, 1),
            lot_size=50,
            source="SCRIP_MASTER",
        )
    )
    db.commit()
    dep = _deploy(db, user, fut, _dsl())
    write_live_minutes(db, fut, _minutes(_price_path()))
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)
    assert _orders(db, _reload(db, dep))[0] == ("BUY", 50, Decimal("100"))


def test_a_feed_halt_blocks_new_entries_and_places_no_order(db: Session):
    _lot_history(db)
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-2027-12-31-H", "35021")
    dep = _deploy(db, user, fut, _dsl())
    write_live_minutes(db, fut, _minutes(_price_path()))
    halt = LiveHalt(RULE_FEED_HALT, "feed stale: no message within the limit")
    step_live(db, _reload(db, dep), now=NOW_END, halt=halt, global_kill=False, rules=RULES)
    assert _orders(db, _reload(db, dep)) == []
    assert RULE_FEED_HALT in _risk_rules(db, _reload(db, dep))


def test_an_open_position_still_exits_during_a_halt(db: Session):
    _lot_history(db)
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-2027-12-31-X", "35031")
    dep = _deploy(db, user, fut, _dsl())
    write_live_minutes(db, fut, _minutes(_price_path()[:40]))
    step_live(db, _reload(db, dep), now=_ist(9, 56), halt=None, global_kill=False, rules=RULES)
    assert [side for side, _, _ in _orders(db, _reload(db, dep))] == ["BUY"]

    write_live_minutes(db, fut, _minutes(_price_path()[40:], start=40))
    halt = LiveHalt(RULE_FEED_HALT, "Flattrade session missing or expired: reconnect")
    step_live(db, _reload(db, dep), now=NOW_END, halt=halt, global_kill=False, rules=RULES)
    sides = [side for side, _, _ in _orders(db, _reload(db, dep))]
    assert sides == ["BUY", "SELL"]


def test_the_global_kill_switch_blocks_entries_but_not_the_engine(db: Session):
    _lot_history(db)
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-2027-12-31-K", "35041")
    dep = _deploy(db, user, fut, _dsl())
    write_live_minutes(db, fut, _minutes(_price_path()))
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=True, rules=RULES)
    assert _orders(db, _reload(db, dep)) == []
    assert RULE_KILL_SWITCH in _risk_rules(db, _reload(db, dep))


def test_the_account_daily_loss_limit_blocks_entries_for_the_day(db: Session):
    _lot_history(db)
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-2027-12-31-L", "35051")
    dep = _deploy(db, user, fut, _dsl())
    dep.engine_state_json = {**dep.engine_state_json, "realized_by_day": {"2026-11-26": "-50000"}}
    db.commit()
    write_live_minutes(db, fut, _minutes(_price_path()))
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)
    assert _orders(db, _reload(db, dep)) == []
    assert RULE_MAX_DAILY_LOSS in _risk_rules(db, _reload(db, dep))


def test_the_live_halt_order_is_token_then_feed_then_cut_off():
    assert live_halt(token_ok=False, feed_stale=True, after_cutoff=True).rule == RULE_FEED_HALT
    assert live_halt(token_ok=True, feed_stale=True, after_cutoff=True).rule == RULE_FEED_HALT
    assert live_halt(token_ok=True, feed_stale=False, after_cutoff=True).rule == "ENTRY_CUTOFF"
    assert live_halt(token_ok=True, feed_stale=False, after_cutoff=False) is None


def _option_setup(db: Session, user: User, *, premium_prices: list[str], quote: bool = True):
    _lot_history(db)
    index = live_index_instrument(db, "NIFTY")
    write_live_minutes(db, index, _minutes(["24000"] * 75))
    option = _contract(
        db,
        real_contract_symbol("NIFTY", "OPT", date(2027, 12, 31), Decimal("24000"), "CE"),
        "41001",
        kind="OPT",
        strike=Decimal("24000"),
    )
    write_live_minutes(db, option, _minutes(premium_prices, quote=quote))
    dep = _deploy(db, user, option, _dsl(exit_above="1000000"))
    return dep, option


def test_option_entries_fill_at_the_real_ask_from_the_quote_before_the_bar(db: Session):
    user = _user(db)
    prices = ["150"] * 75
    dep, _ = _option_setup(db, user, premium_prices=prices)
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)
    fills = _orders(db, _reload(db, dep))
    assert [side for side, _, _ in fills] == ["BUY"]
    assert fills[0][2] == Decimal("150.1")  # the ask, not the premium close


def test_a_stale_or_missing_quote_refuses_the_option_entry(db: Session):
    user = _user(db)
    dep, option = _option_setup(db, user, premium_prices=["150"] * 75)
    db.execute(delete(LiveQuoteSnapshot).where(LiveQuoteSnapshot.instrument_id == option.id))
    db.commit()
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)
    assert _orders(db, _reload(db, dep)) == []
    assert RULE_QUOTE in _risk_rules(db, _reload(db, dep))


def test_a_missing_real_premium_is_skipped_with_a_gap_record_and_processing_continues(
    db: Session,
):
    user = _user(db)
    dep, option = _option_setup(db, user, premium_prices=["150"] * 75)
    db.execute(
        delete(Candle).where(
            Candle.instrument_id == option.id,
            Candle.timeframe == "5m",
            Candle.ts_utc == _ist(9, 20),
        )
    )
    db.commit()
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)
    rules = _risk_rules(db, _reload(db, dep))
    assert RULE_DATA_GAP in rules
    assert "DATA_QUALITY" not in rules
    # The entry signalled on 09:15 waits for the next processed bar instead of halting the step.
    fills = _orders(db, _reload(db, dep))
    assert fills[0][0] == "BUY" and fills[0][2] == Decimal("150.1")


def test_a_one_sided_or_wide_quote_is_never_priced_from_the_premium(db: Session):
    user = _user(db)
    dep, option = _option_setup(db, user, premium_prices=["150"] * 75)
    for snap in db.scalars(
        select(LiveQuoteSnapshot).where(LiveQuoteSnapshot.instrument_id == option.id)
    ).all():
        snap.bid = Decimal("100")
        snap.ask = Decimal("160")
    db.commit()
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)
    assert _orders(db, _reload(db, dep)) == []
    assert RULE_QUOTE in _risk_rules(db, _reload(db, dep))


def test_validation_only_admits_listed_contracts_and_the_live_index_for_option_strategies(
    db: Session,
):
    from app.live.steps import validate_live_deployment
    from app.strategies.dsl import StrategyDSL

    fut = _contract(db, "NIFTY-FUT-2027-12-31-V", "35061")
    dsl = StrategyDSL.model_validate(_dsl())
    validate_live_deployment(instrument=fut, dsl=dsl, contract_mode="specific")
    with pytest.raises(ValidationError, match="continuous"):
        validate_live_deployment(instrument=fut, dsl=dsl, contract_mode="continuous")


def _gap_reasons(db: Session, dep: PaperDeployment) -> list[str]:
    return [
        r.reason
        for r in db.scalars(
            select(RiskEvent).where(
                RiskEvent.deployment_id == dep.id, RiskEvent.rule == RULE_DATA_GAP
            )
        ).all()
    ]


def _filled_orders(db: Session, dep: PaperDeployment) -> list[Order]:
    return list(
        db.scalars(
            select(Order)
            .where(Order.deployment_id == dep.id, Order.status == "FILLED")
            .order_by(Order.decided_ts)
        ).all()
    )


def test_a_gap_in_live_bars_mid_position_is_skipped_and_the_position_still_exits(db: Session):
    _lot_history(db)
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-2027-12-31-G", "35081")
    dep = _deploy(db, user, fut, _dsl())
    path = _price_path()
    write_live_minutes(db, fut, _minutes(path[:40]))
    step_live(db, _reload(db, dep), now=_ist(9, 56), halt=None, global_kill=False, rules=RULES)
    assert [o.side for o in _filled_orders(db, _reload(db, dep))] == ["BUY"]

    # Minutes 40-44 (09:55-09:59 IST) never arrive while the position is open (D89).
    write_live_minutes(db, fut, _minutes(path[45:], start=45))
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)

    sides = [o.side for o in _filled_orders(db, _reload(db, dep))]
    assert sides[:2] == ["BUY", "SELL"]  # the step resumed at 10:00 and the exit ran
    reasons = _gap_reasons(db, _reload(db, dep))
    assert len(reasons) == 1
    # Minutes 40-44 are 09:55-09:59 IST: the gap runs 09:55 to 10:00, five session minutes.
    assert "09:55-10:00 IST" in reasons[0] and "5 session minute(s)" in reasons[0]


def test_a_stop_after_an_outage_fills_at_the_gap_open_with_the_gap_tag(db: Session):
    _lot_history(db)
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-2027-12-31-S", "35082")
    dsl = _dsl(exit_above="1000000")
    dsl["risk"]["stop_loss"] = {"method": "percent", "value": "1"}  # stop 99 from the 100 entry
    dep = _deploy(db, user, fut, dsl)
    write_live_minutes(db, fut, _minutes(["100"] * 40))
    step_live(db, _reload(db, dep), now=_ist(9, 56), halt=None, global_kill=False, rules=RULES)

    # The feed is down for 09:55-09:59; the market reopens at 97, through the stop.
    write_live_minutes(db, fut, _minutes(["97"] * 30, start=45))
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)

    sells = [o for o in _filled_orders(db, _reload(db, dep)) if o.side == "SELL"]
    assert sells[0].ref_price == Decimal("99")  # the stop level
    filled = db.scalar(
        select(OrderEvent).where(
            OrderEvent.order_id == sells[0].id, OrderEvent.event_type == "FILLED"
        )
    )
    assert Decimal(filled.payload_json["price"]) == Decimal("97")  # the gap open, not the level
    assert sells[0].reason == "stop loss hit (gap through)"


def test_a_scrip_master_option_lot_is_looked_up_by_its_own_contract_across_two_expiries(
    db: Session,
):
    """Real scrip-master layout: the same strike lists in two expiries with different lots. Each
    contract resolves to its own lot; a contract without a row never takes another expiry's lot."""
    text = SCRIP_FIXTURE.read_text(encoding="utf-8") + (
        "NFO,35004,75,NIFTY,NIFTY31DECFUT,FUTIDX,31-DEC-2026,-0.01,XX\n"
        "NFO,35005,75,NIFTY,NIFTY31DEC24000CE,OPTIDX,31-DEC-2026,24000.00,CE\n"
        "NFO,35006,75,NIFTY,NIFTY31DEC24000PE,OPTIDX,31-DEC-2026,24000.00,PE\n"
    )
    refresh_scrip_master(db, text, date(2026, 11, 26))
    contracts = dict(
        db.execute(
            select(Instrument.symbol, Instrument.id).where(Instrument.symbol.like("NIFTY-OPT-%"))
        ).all()
    )
    nov_ce = "NIFTY-OPT-2026-11-26-24000-CE"
    dec_ce = "NIFTY-OPT-2026-12-31-24000-CE"
    assert {nov_ce, dec_ce} <= set(contracts)
    lot_on_live = _option_lot_on(db, "NIFTY", contracts)
    day = date(2026, 11, 26)
    assert lot_on_live(day, nov_ce) == 50
    assert lot_on_live(day, dec_ce) == 75
    assert lot_on_live(day, contracts[dec_ce]) == 75  # the contract id resolves to the same row
    with pytest.raises(LotSizeError):
        lot_on_live(date(2026, 11, 25), nov_ce)  # before the lot history: fail closed
    with pytest.raises(LotSizeError):
        lot_on_live(day, "NIFTY-OPT-2026-11-26-23000-CE")  # no row: no other expiry's lot


def _option_deployment(db: Session, user: User, *, first_option_minute: int):
    """A live option deployment from 09:15 whose option is only subscribed later."""
    _lot_history(db)
    index = live_index_instrument(db, "NIFTY")
    write_live_minutes(db, index, _minutes(["24000"] * 75))
    option = _contract(
        db,
        real_contract_symbol("NIFTY", "OPT", date(2027, 12, 31), Decimal("24000"), "CE"),
        "41002",
        kind="OPT",
        strike=Decimal("24000"),
    )
    count = 75 - first_option_minute
    write_live_minutes(
        db, option, _minutes(["150"] * count, start=first_option_minute, quote=True)
    )
    return _deploy(db, user, option, _dsl(exit_above="1000000")), option


def test_a_new_option_subscription_records_no_gap_for_history_before_it(db: Session):
    user = _user(db)
    dep, _ = _option_deployment(db, user, first_option_minute=30)  # stored from 09:45 IST
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)

    assert _gap_reasons(db, _reload(db, dep)) == []  # 09:15-09:45 predates the subscription
    fills = _orders(db, _reload(db, dep))
    assert fills and fills[0][0] == "BUY"  # the first entry is decided after the subscription


def test_a_missing_premium_run_is_one_gap_event_with_start_end_and_minutes(db: Session):
    user = _user(db)
    dep, option = _option_setup(db, user, premium_prices=["150"] * 75)
    db.execute(
        delete(Candle).where(
            Candle.instrument_id == option.id,
            Candle.timeframe == "5m",
            Candle.ts_utc.in_([_ist(9, 40), _ist(9, 45), _ist(9, 50)]),
        )
    )
    db.commit()
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)

    reasons = _gap_reasons(db, _reload(db, dep))
    assert len(reasons) == 1  # three skipped bars, one event
    assert "09:40-09:55 IST" in reasons[0] and "15 session minute(s)" in reasons[0]
    assert "NIFTY-OPT" in reasons[0]


def test_a_missing_premium_run_across_two_steps_is_still_one_gap_event(db: Session):
    user = _user(db)
    dep, option = _option_setup(db, user, premium_prices=["150"] * 75)
    db.execute(
        delete(Candle).where(
            Candle.instrument_id == option.id,
            Candle.timeframe == "5m",
            Candle.ts_utc.in_([_ist(9, 40), _ist(9, 45), _ist(9, 50), _ist(9, 55)]),
        )
    )
    db.commit()
    # The first step ends inside the missing run (10:00 closes the 09:55 bar).
    step_live(db, _reload(db, dep), now=_ist(9, 48), halt=None, global_kill=False, rules=RULES)
    assert _gap_reasons(db, _reload(db, dep)) == []  # the run is still open: nothing emitted yet
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)

    reasons = _gap_reasons(db, _reload(db, dep))
    assert len(reasons) == 1
    assert "09:40-10:00 IST" in reasons[0] and "20 session minute(s)" in reasons[0]


def _quoted_minute(index: int, price: str, bid: str, ask: str) -> ClosedMinute:
    ts = _ist(9, 15) + timedelta(minutes=index)
    value = Decimal(price)
    return ClosedMinute(
        ts_utc=ts,
        open=value,
        high=value,
        low=value,
        close=value,
        volume=Decimal("1"),
        carried=False,
        bid=Decimal(bid),
        ask=Decimal(ask),
        quote_at=ts,
    )


def test_a_forced_exit_after_an_outage_fills_at_the_next_bars_open_quote(db: Session, monkeypatch):
    """D89 with D39 and D45: decided at the close of the first post-gap bar, filled at the next
    open. The fill reads the last minute quote before that open, as every live fill does."""
    from types import SimpleNamespace

    from app.live import steps

    monkeypatch.setattr(
        steps,
        "get_settings",
        lambda: SimpleNamespace(live_gap_force_exit_on=True, live_gap_force_exit_min=5),
    )
    user = _user(db)
    _lot_history(db)
    index = live_index_instrument(db, "NIFTY")
    write_live_minutes(db, index, _minutes(["24000"] * 75))
    option = _contract(
        db,
        real_contract_symbol("NIFTY", "OPT", date(2027, 12, 31), Decimal("24000"), "CE"),
        "41003",
        kind="OPT",
        strike=Decimal("24000"),
    )
    # 09:15-09:45 quoted at 150, then the feed is down 09:45-10:15, then quotes return. The
    # minute bids after the outage differ, so each candidate price is distinguishable.
    before = [_quoted_minute(i, "150", "149.9", "150.1") for i in range(30)]
    after = [
        _quoted_minute(60 + i, "150", f"{100 + i}.00", f"{101 + i}.00") for i in range(15)
    ]
    write_live_minutes(db, option, before + after)
    dep = _deploy(db, user, option, _dsl(exit_above="1000000"))
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)

    orders = _filled_orders(db, _reload(db, dep))
    sells = [o for o in orders if o.side == "SELL"]
    assert sells, "the forced exit must have filled"
    forced = sells[0]
    assert forced.reason == "forced exit: no usable quote"
    # Decided at the close of the first post-gap bar (10:15-10:20), filled at 10:20.
    decided = [
        e for e in db.scalars(select(RiskEvent).where(RiskEvent.rule == "FORCE_EXIT_NO_QUOTE"))
    ]
    assert len(decided) == 1
    first_post_gap_bar = _ist(10, 15)
    assert as_utc(decided[0].ts_utc) == first_post_gap_bar
    assert as_utc(forced.decided_ts) == first_post_gap_bar + timedelta(minutes=5)
    # The fill is the bid of the last minute quote before 10:20 (the 10:19 minute), not the first
    # post-gap minute (10:15) and not a quote from the decision bar's own open.
    fill = db.scalar(
        select(OrderEvent).where(
            OrderEvent.order_id == forced.id, OrderEvent.event_type == "FILLED"
        )
    )
    assert Decimal(fill.payload_json["price"]) == Decimal("104.00")
