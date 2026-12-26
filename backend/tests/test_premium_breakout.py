"""Option premium breakout (rule document 1.8, D157).

Fixture premiums only: nothing here is market data. The tests prove the rule: the reference is
taken from a closed bar, the side that rises first is bought at the next bar's open, one entry a
day, no look-ahead, the entry and exit rules are not read, and every engine but the Indian
backtest refuses the document.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.backtest.service as backtest_service
from app.backtest.simulator import TIME_EXIT, SimConfig, simulate
from app.db.models import Candle, Instrument, Strategy, StrategyVersion, User
from app.fno.costs import fno_cost_model
from app.fno.margin import margin_model_from_config
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE, real_contract_symbol
from app.live.premium import LiveOptionPricer
from app.options.premium_breakout import BreakoutWatch, side_selection
from app.options.selection import Selection
from app.strategies.checks_v15 import backtest_only_features
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar
from app.strategies.templates import list_templates
from app.strategies.validator import validate_dsl
from tests.test_option_backtest_api import BACKTESTS, FIXED_NOW, FROM, STRATEGIES, TO

API = "/api/v1"
MONDAY = datetime(2026, 10, 26, 3, 45, tzinfo=UTC)  # 09:15 IST
TUESDAY = MONDAY + timedelta(days=1)
STEP = timedelta(minutes=15)
BARS_PER_DAY = 25  # 09:15 to 15:15 IST at 15m
EXPIRY = date(2026, 10, 29)  # Thursday: the NIFTY weekly expiry of that week
ALWAYS = {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}
REFERENCE_BAR = 1  # the 09:30 bar ends at 09:45


def D(value) -> Decimal:
    return Decimal(str(value))


def doc(**changes) -> dict:
    """Entry and exit are always true: a run that read them would trade on the first bar."""
    base = {
        "dsl_schema_version": "1.8",
        "meta": {"name": "premium breakout"},
        "context": {"timeframe": "15m", "exit_time": "15:00"},
        "indicators": [],
        "entry": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
        "exit": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
        "premium_breakout": {
            "reference_time": "09:45",
            "rise": {"method": "points", "value": "10"},
            "strike_offset": 0,
            "expiry": "CURRENT_WEEK",
            "sides": "both",
        },
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "50"},
            "stop_loss": {"method": "percent", "value": "50"},
        },
    }
    for key, value in changes.items():
        if key in base["premium_breakout"] or key == "rise":
            base["premium_breakout"][key] = value
        elif value is None:
            base.pop(key, None)
        else:
            base[key] = value
    return base


def paths(document: dict) -> list[str]:
    return sorted({e.path for e in validate_dsl(document).errors})


def dsl(**changes) -> StrategyDSL:
    checked = validate_dsl(doc(**changes))
    assert checked.dsl is not None, checked.errors
    return checked.dsl


def symbol(right: str, strike: int = 24000) -> str:
    return real_contract_symbol("NIFTY", "OPT", EXPIRY, D(strike), right)


def index_bars(start: datetime = MONDAY, close: int = 24010) -> list[Bar]:
    return [
        Bar(
            ts=start + STEP * k,
            open=D(close),
            high=D(close + 2),
            low=D(close - 2),
            close=D(close),
            volume=D(1000),
        )
        for k in range(BARS_PER_DAY)
    ]


def premiums(
    closes: dict[str, dict[int, int]], start: datetime = MONDAY, strike: int = 24000
) -> dict:
    """A premium bar for every index bar. `closes[right][k]` sets the close from bar k on; the
    open of a bar is the close before it."""
    out: dict = {}
    for right, changes in closes.items():
        last = changes[0]
        for k in range(BARS_PER_DAY):
            close = changes.get(k, last)
            bar = (D(last), D(max(last, close)), D(min(last, close)), D(close))
            out[(symbol(right, strike), start + STEP * k)] = bar
            last = close
    return out


def pricer(table: dict) -> LiveOptionPricer:
    return LiveOptionPricer(
        "NIFTY",
        premiums=table,
        selector=Selection("CE", "ATM", "CURRENT_WEEK"),
        rights=("CE", "PE"),
    )


def cfg(table: dict) -> SimConfig:
    return SimConfig(
        initial_capital=D(5_000_000),
        slippage_bps=D(0),
        lot_size=50,
        tick_size=D("0.05"),
        cost_model=fno_cost_model("OPT"),
        segment="OPT",
        product="NRML",
        underlying="NIFTY",
        no_entry_days_before_expiry=0,
        margin_model=margin_model_from_config(),
        option_pricer=pricer(table),
    )


# ------------------------------------------------------------------ the document


def test_a_valid_document_passes_and_is_backtest_only():
    checked = dsl()
    assert checked.premium_breakout is not None
    assert backtest_only_features(checked) == ["an option premium breakout"]
    assert checked.model_dump(mode="json")["premium_breakout"]["rise"] == {
        "method": "points",
        "value": "10",
    }


def test_an_older_version_names_the_block():
    assert paths(doc(dsl_schema_version="1.7")) == ["premium_breakout"]


def test_documents_without_the_block_are_written_as_before():
    for template in list_templates():
        dumped = StrategyDSL.model_validate(template["dsl_json"]).model_dump(mode="json")
        assert ("premium_breakout" in dumped) == (template["id"] == "premium_breakout")


def test_the_template_is_a_valid_document():
    template = next(t for t in list_templates() if t["id"] == "premium_breakout")
    checked = validate_dsl(template["dsl_json"])
    assert checked.dsl is not None, checked.errors
    assert checked.dsl.premium_breakout is not None
    assert checked.dsl.premium_breakout.expiry == "NEXT_WEEK"


@pytest.mark.parametrize(
    ("changes", "path"),
    [
        ({"option": {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"}}, "option"),
        (
            {
                "short_entry": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
                "short_exit": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
            },
            "short_entry",
        ),
        ({"context": {"timeframe": "1d"}}, "context.timeframe"),
        ({"reference_time": "09:00"}, "premium_breakout.reference_time"),
        ({"reference_time": "15:30"}, "premium_breakout.reference_time"),
        ({"reference_time": "15:05"}, "premium_breakout.reference_time"),  # after the exit time
        (
            {"context": {"timeframe": "15m", "session_filter": {"start": "09:15", "end": "09:45"}}},
            "premium_breakout.reference_time",
        ),
        ({"rise": {"method": "percent", "value": "1001"}}, "premium_breakout.rise.value"),
        ({"rise": {"method": "points", "value": "0"}}, "premium_breakout.rise.value"),
        ({"strike_offset": 6}, "premium_breakout.strike_offset"),
        ({"sides": "BOTH"}, "premium_breakout.sides"),
    ],
)
def test_a_bad_document_names_the_field(changes, path):
    assert paths(doc(**changes)) == [path]


def test_a_stop_in_index_units_is_refused():
    bad = doc()
    bad["risk"]["stop_loss"] = {"method": "points", "value": "20"}
    assert paths(bad) == ["risk.stop_loss.method"]


def test_the_offset_is_out_of_the_money_on_both_sides():
    spec = dsl(strike_offset=2).premium_breakout
    assert spec is not None
    assert side_selection(spec, "CE").moneyness == "ATM+2"
    assert side_selection(spec, "PE").moneyness == "ATM-2"
    inside = dsl(strike_offset=-1).premium_breakout
    assert inside is not None
    assert side_selection(inside, "CE").moneyness == "ATM-1"
    assert side_selection(inside, "PE").moneyness == "ATM+1"


# ------------------------------------------------------------------ the watch


def watch_for(table: dict, **changes) -> BreakoutWatch:
    spec = dsl(**changes).premium_breakout
    assert spec is not None
    return BreakoutWatch(spec, pricer(table), "15m")


def feed(watch: BreakoutWatch, bars: list[Bar], upto: int | None = None, may_enter: bool = True):
    """The decisions of the bars fed, by bar number."""
    out = {}
    for k, bar in enumerate(bars[:upto]):
        seen = watch.step(bar.ts, MONDAY.date(), bar.close, may_enter=may_enter)
        if seen.leg is not None or seen.skip is not None:
            out[k] = seen
    return out


def test_the_reference_is_the_close_of_the_bar_that_ends_at_the_time():
    table = premiums({"CE": {0: 120, 1: 125, 2: 126}, "PE": {0: 100, 1: 95}})
    watch = watch_for(table)
    assert feed(watch, index_bars()) == {}
    record = watch.days[0]
    assert record.reference_ts == MONDAY + STEP * 2  # 09:45 IST
    assert {r: p for r, (_, p) in record.references.items()} == {"CE": D(125), "PE": D(95)}
    assert record.references["CE"][0].strike == D(24000)
    assert record.references["PE"][0].expiry == EXPIRY


def test_the_side_that_rises_is_chosen_on_the_bar_that_closes_above():
    table = premiums({"CE": {0: 120}, "PE": {0: 100, 3: 109, 4: 110}})
    seen = feed(watch_for(table), index_bars())
    assert list(seen) == [4]  # 109 is not enough; 110 is exactly the rise
    assert seen[4].leg is not None and seen[4].leg.right == "PE"


def test_only_the_first_breakout_of_a_day_is_taken():
    table = premiums({"CE": {0: 120, 6: 150}, "PE": {0: 100, 3: 115}})
    watch = watch_for(table)
    seen = feed(watch, index_bars())
    assert list(seen) == [3]
    assert watch.days[0].side == "PE" and watch.days[0].premium == D(115)


def test_the_larger_rise_wins_and_a_tie_takes_neither():
    both = premiums({"CE": {0: 120, 3: 135}, "PE": {0: 100, 3: 112}})
    seen = feed(watch_for(both), index_bars())
    assert seen[3].leg is not None and seen[3].leg.right == "CE"
    tie = premiums({"CE": {0: 120, 3: 132}, "PE": {0: 100, 3: 112, 4: 111}})
    seen = feed(watch_for(tie), index_bars())
    assert seen[3].leg is None and "neither taken" in (seen[3].skip or "")
    assert seen[4].leg is not None and seen[4].leg.right == "CE"  # the put fell back


def test_a_percent_rise_is_measured_on_each_reference():
    # 10 % of 120 is 12 and of 40 is 4: the put breaks out with a 5 point rise, the call does not.
    table = premiums({"CE": {0: 120, 3: 130}, "PE": {0: 40, 3: 45}})
    seen = feed(watch_for(table, rise={"method": "percent", "value": "10"}), index_bars())
    assert seen[3].leg is not None and seen[3].leg.right == "PE"


def test_one_side_only_ignores_the_other():
    table = premiums({"CE": {0: 120, 5: 140}, "PE": {0: 100, 3: 130}})
    seen = feed(watch_for(table, sides="CE"), index_bars())
    assert list(seen) == [5] and seen[5].leg is not None and seen[5].leg.right == "CE"


def test_the_reference_is_recorded_while_entries_are_closed():
    table = premiums({"CE": {0: 120, 3: 140}, "PE": {0: 100}})
    watch = watch_for(table)
    assert feed(watch, index_bars(), may_enter=False) == {}
    assert watch.days[0].reference_ts is not None and watch.days[0].side is None


def test_a_missing_reference_premium_ends_the_day_without_an_estimate():
    table = premiums({"CE": {0: 120, 3: 140}, "PE": {0: 100}})
    del table[(symbol("PE"), MONDAY + STEP * REFERENCE_BAR)]
    watch = watch_for(table)
    seen = feed(watch, index_bars())
    assert list(seen) == [REFERENCE_BAR]
    assert seen[REFERENCE_BAR].leg is None
    assert (seen[REFERENCE_BAR].skip or "").startswith("REAL_PREMIUM")
    assert watch.days[0].references == {}


def test_a_missing_bar_later_only_mutes_that_side_on_that_bar():
    table = premiums({"CE": {0: 120}, "PE": {0: 100, 3: 115}})
    del table[(symbol("PE"), MONDAY + STEP * 3)]
    seen = feed(watch_for(table), index_bars())
    assert list(seen) == [4] and seen[4].leg is not None and seen[4].leg.right == "PE"


def test_a_decision_does_not_change_when_later_bars_change():
    """No look-ahead: everything decided up to the breakout bar is the same when what follows is
    different."""
    first = premiums({"CE": {0: 120}, "PE": {0: 100, 3: 115}})
    other = premiums({"CE": {0: 120, 4: 300}, "PE": {0: 100, 3: 115, 4: 1}})
    a, b = watch_for(first), watch_for(other)
    assert feed(a, index_bars(), upto=4).keys() == feed(b, index_bars(), upto=4).keys() == {3}
    assert a.days[0].to_json() == b.days[0].to_json()


# ------------------------------------------------------------------ the backtest


def test_the_put_is_bought_at_the_next_open_and_the_rules_are_not_read():
    table = premiums({"CE": {0: 120, 8: 160}, "PE": {0: 100, 3: 115, 4: 118}})
    result = simulate(dsl(), index_bars(), cfg(table))
    assert len(result.trades) == 1  # entry ALWAYS would have traded at 09:30; the call is ignored
    trade = result.trades[0]
    assert trade.instrument_id == symbol("PE")
    assert trade.entry_ts == MONDAY + STEP * 4 and trade.entry_price == D(115)
    assert trade.side != "SHORT" and trade.qty == 50
    assert trade.exit_reason == TIME_EXIT  # exit ALWAYS would have closed it at 10:30
    assert trade.exit_ts == MONDAY + STEP * 23  # the 15:00 bar
    assert [d.side for d in result.breakout_days] == ["PE"]


def test_the_stop_is_a_percent_of_the_premium():
    table = premiums({"CE": {0: 120}, "PE": {0: 100, 3: 115, 6: 50}})
    result = simulate(dsl(), index_bars(), cfg(table))
    assert len(result.trades) == 1
    assert "stop" in result.trades[0].exit_reason.lower()
    assert result.trades[0].exit_price == D("57.5")  # half of the 115 fill


def test_no_entry_after_the_entry_session_ends():
    table = premiums({"CE": {0: 120}, "PE": {0: 100, 8: 130}})
    early = dsl(context={"timeframe": "15m", "session_filter": {"start": "09:15", "end": "10:30"}})
    assert simulate(early, index_bars(), cfg(table)).trades == []


def test_each_day_takes_its_own_reference_and_one_trade():
    bars = index_bars() + index_bars(TUESDAY, close=24110)
    table = premiums({"CE": {0: 120}, "PE": {0: 100, 3: 115, 4: 100, 10: 140}})
    table.update(premiums({"CE": {0: 90, 5: 104}, "PE": {0: 80}}, start=TUESDAY, strike=24100))
    result = simulate(dsl(), bars, cfg(table))
    assert [t.instrument_id for t in result.trades] == [symbol("PE"), symbol("CE", 24100)]
    assert [t.entry_ts for t in result.trades] == [MONDAY + STEP * 4, TUESDAY + STEP * 6]
    assert [d.to_json()["index_close"] for d in result.breakout_days] == [
        "24010.000000",
        "24110.000000",
    ]


def test_trades_before_a_bar_do_not_change_when_later_bars_change():
    bars = index_bars() + index_bars(TUESDAY, close=24110)
    monday = premiums({"CE": {0: 120}, "PE": {0: 100, 3: 115}})
    quiet = {**monday, **premiums({"CE": {0: 90}, "PE": {0: 80}}, start=TUESDAY, strike=24100)}
    busy = {
        **monday,
        **premiums({"CE": {0: 90, 2: 400}, "PE": {0: 80, 2: 1}}, start=TUESDAY, strike=24100),
    }
    a = simulate(dsl(), bars, cfg(quiet)).trades
    b = simulate(dsl(), bars, cfg(busy)).trades
    assert (a[0].entry_ts, a[0].entry_price, a[0].exit_ts, a[0].exit_price) == (
        b[0].entry_ts,
        b[0].entry_price,
        b[0].exit_ts,
        b[0].exit_price,
    )


# ------------------------------------------------------------------ through the API


@pytest.fixture
def world(db: Session, user: User, monkeypatch):
    monkeypatch.setattr(backtest_service, "now_utc", lambda: FIXED_NOW)
    db.add_all(
        [
            Instrument(id="inst-nifty", symbol="NIFTY 50", exchange="NSE", segment="IDX"),
            Instrument(
                id="inst-live",
                symbol="NIFTY-LIVE",
                exchange="NSE",
                segment="IDX",
                name="live",
                underlying_symbol="NIFTY",
                data_source=REAL_LIVE_SOURCE,
            ),
            Strategy(id="strat-pb", user_id=user.id, name="premium breakout"),
            StrategyVersion(
                id="ver-pb",
                strategy_id="strat-pb",
                version_int=1,
                dsl_json=dsl().model_dump(mode="json"),
                dsl_schema_version="1.8",
            ),
        ]
    )
    db.commit()


def body(instrument_id: str) -> dict:
    return {
        "strategy_version_id": "ver-pb",
        "instrument_id": instrument_id,
        "from_ts": FROM,
        "to_ts": TO,
        "initial_capital": "5000000",
        "slippage_bps": "0",
        "cost_model": "in_fno_v1",
    }


def report_of(client: TestClient, headers, run_id: str) -> dict:
    return client.get(f"{BACKTESTS}/{run_id}/report", headers=headers).json()


def test_the_form_document_saves_through_the_api(client: TestClient, auth_headers):
    sid = client.post(STRATEGIES, json={"name": "pb"}, headers=auth_headers).json()["id"]
    saved = client.post(
        f"{STRATEGIES}/{sid}/versions", json={"dsl_json": doc()}, headers=auth_headers
    )
    assert saved.status_code == 200, saved.text
    old = client.post(
        f"{STRATEGIES}/{sid}/versions",
        json={"dsl_json": doc(dsl_schema_version="1.5")},
        headers=auth_headers,
    )
    assert old.status_code == 422
    assert [e["path"] for e in old.json()["error"]["details"]["errors"]] == ["premium_breakout"]


def test_a_model_run_reports_each_day_and_repeats(client: TestClient, auth_headers, world):
    r = client.post(BACKTESTS, json=body("inst-nifty"), headers=auth_headers)
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["status"] == "SUCCEEDED"
    report = report_of(client, auth_headers, run["id"])
    block = report["premium_breakout"]
    assert block["rule"]["reference_time"] == "09:45"
    assert block["days"], "the window holds four sessions"
    for day in block["days"]:
        assert {ref["right"] for ref in day["references"]} == {"CE", "PE"}
        assert len({ref["strike"] for ref in day["references"]}) == 1
    taken = [day for day in block["days"] if day["side"] is not None]
    trades = client.get(f"{BACKTESTS}/{run['id']}/trades", headers=auth_headers).json()
    assert len(trades) <= len(taken) <= len(block["days"])
    again = client.post(BACKTESTS, json=body("inst-nifty"), headers=auth_headers).json()
    assert again["result_sha256"] == run["result_sha256"]


def add_real_contracts(db: Session) -> None:
    table = premiums({"CE": {0: 120}, "PE": {0: 100, 3: 115}})
    for right in ("CE", "PE"):
        db.add(
            Instrument(
                id=f"inst-{right}",
                symbol=symbol(right),
                exchange="NFO",
                segment="OPT",
                underlying_symbol="NIFTY",
                expiry_date=EXPIRY,
                strike=D(24000),
                option_type=right,
                lot_size=50,
                data_source=SCRIP_MASTER_SOURCE,
            )
        )
    rows = [("inst-live", bar.ts, (bar.open, bar.high, bar.low, bar.close)) for bar in index_bars()]
    rows += [(f"inst-{key[0].split('-')[-1][-2:]}", key[1], value) for key, value in table.items()]
    for instrument_id, ts, (o, h, lo, c) in rows:
        db.add(
            Candle(
                instrument_id=instrument_id,
                timeframe="15m",
                ts_utc=ts,
                open=o,
                high=h,
                low=lo,
                close=c,
                volume=D(1000),
                quality_flags="",
            )
        )
    db.commit()


def test_a_real_run_reads_both_sides_from_stored_candles(
    client: TestClient, auth_headers, db: Session, world
):
    add_real_contracts(db)
    r = client.post(BACKTESTS, json=body("inst-live"), headers=auth_headers)
    assert r.status_code == 200, r.text
    report = report_of(client, auth_headers, r.json()["id"])
    assert report["data_snapshot"]["premium_source"] == "REAL"
    assert report["data_snapshot"]["premium_contracts"] == 2
    day = report["premium_breakout"]["days"][0]
    assert day["side"] == "PE" and day["premium"] == "115.000000"
    assert [ref["premium"] for ref in day["references"]] == ["120.000000", "100.000000"]
    assert len(report["trades"]) == 1 and Decimal(report["trades"][0]["entry_price"]) == D(115)


def test_paper_trading_refuses_the_document(client: TestClient, auth_headers, world):
    account = client.post(
        f"{API}/paper/accounts", json={"name": "A", "capital": "1000000"}, headers=auth_headers
    ).json()["id"]
    r = client.post(
        f"{API}/paper/deployments",
        json={
            "account_id": account,
            "strategy_version_id": "ver-pb",
            "instrument_id": "inst-nifty",
            "from_ts": FROM,
            "slippage_bps": "5",
        },
        headers=auth_headers,
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "BACKTEST_ONLY_FEATURE"
    assert "premium breakout" in r.json()["error"]["message"]


def test_a_contract_is_refused_as_the_instrument(
    client: TestClient, auth_headers, db: Session, world
):
    add_real_contracts(db)
    r = client.post(BACKTESTS, json=body("inst-CE"), headers=auth_headers)
    assert r.status_code == 422, r.text
    assert "choose the underlying" in r.json()["error"]["message"]
