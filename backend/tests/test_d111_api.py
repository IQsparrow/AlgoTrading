"""D111 through the API (docs/28): multi-leg runs on the model pricer and on fixture real
candles, partial-exit runs, the added report and storage fields, reproducibility, the sweep, and
the refusals in the paper, live-paper and Forex paths.

Fixture candles only: nothing here is real market data.
"""

from __future__ import annotations

import copy
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.backtest.service as backtest_service
from app.backtest.multileg import MARGIN_RULE
from app.core.errors import ValidationError
from app.data.sample import synthetic_bars, write_csv
from app.db.models import (
    BacktestRun,
    Candle,
    Instrument,
    PaperDeployment,
    Strategy,
    StrategyVersion,
    User,
)
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE, real_contract_symbol
from app.fx.pairs import ensure_pairs, list_pairs
from app.live.quotes import QuoteRules
from app.live.steps import step_live, validate_live_deployment
from app.paper.engine import EngineState
from app.paper.service import create_account, create_deployment
from app.strategies.checks_v15 import BacktestOnlyFeature
from app.strategies.dsl import StrategyDSL
from app.strategies.validator import validate_dsl
from tests.test_dsl_v15 import IRON_CONDOR, STRADDLE, STRANGLE, VERTICAL, leg, legs_doc, partial_doc

API = "/api/v1"
BACKTESTS = f"{API}/backtests"
FIXED_NOW = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
FROM = "2026-10-26T00:00:00+05:30"
TO = "2026-10-29T23:59:59+05:30"  # Thursday 29 Oct 2026 is the NIFTY weekly expiry
EXPIRY = date(2026, 10, 29)
NEVER = {
    "type": "group",
    "op": "AND",
    "conditions": [{"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}],
}


def D(value) -> Decimal:
    return Decimal(str(value))


@pytest.fixture
def world(db: Session, user: User, monkeypatch):
    monkeypatch.setattr(backtest_service, "now_utc", lambda: FIXED_NOW)
    db.add_all(
        [
            Instrument(id="inst-nifty", symbol="NIFTY 50", exchange="NSE", segment="IDX"),
            Strategy(id="strat-d111", user_id=user.id, name="d111"),
        ]
    )
    db.commit()


def store(db: Session, version_id: str, doc: dict) -> str:
    checked = validate_dsl(doc)
    assert checked.dsl is not None, checked.errors
    count = db.scalar(select(func.count()).select_from(StrategyVersion)) or 0
    db.add(
        StrategyVersion(
            id=version_id,
            strategy_id="strat-d111",
            version_int=count + 1,
            dsl_json=checked.dsl.model_dump(mode="json"),
            dsl_schema_version=checked.dsl.dsl_schema_version,
        )
    )
    db.commit()
    return version_id


def body(version_id: str, instrument_id: str = "inst-nifty", **overrides) -> dict:
    out = {
        "strategy_version_id": version_id,
        "instrument_id": instrument_id,
        "from_ts": FROM,
        "to_ts": TO,
        "initial_capital": "5000000",
        "slippage_bps": "5",
        "cost_model": "in_fno_v1",
    }
    out.update(overrides)
    return out


def report_of(client: TestClient, headers, run_id: str) -> dict:
    return client.get(f"{BACKTESTS}/{run_id}/report", headers=headers).json()


def held_to_exit(legs: list[dict]) -> dict:
    doc = legs_doc(legs)
    doc["exit"] = copy.deepcopy(NEVER)
    return doc


# ---------------------------------------------------------------- multi-leg on the model


@pytest.mark.parametrize(
    ("name", "legs"),
    [
        ("vertical", VERTICAL),
        ("straddle", STRADDLE),
        ("strangle", STRANGLE),
        ("condor", IRON_CONDOR),
    ],
)
def test_each_structure_backtests_with_legs_costs_and_exact_reconciliation(
    client: TestClient, auth_headers, db: Session, world, name, legs
):
    store(db, f"ver-{name}", held_to_exit(legs))
    run = client.post(BACKTESTS, json=body(f"ver-{name}"), headers=auth_headers)
    assert run.status_code == 200, run.text
    assert run.json()["premium_source"]["source"] == "MODEL"
    report = report_of(client, auth_headers, run.json()["id"])
    trades = report["trades"]
    assert trades, "the structure must trade, or the run proves nothing"

    assert report["multi_leg"]["margin"]["rule"] == MARGIN_RULE
    assert "Conservative" in report["multi_leg"]["margin"]["note"]
    assert [item["action"] for item in report["multi_leg"]["legs"]] == [x["action"] for x in legs]
    assert [p["position"] for p in report["positions"]] == list(range(1, len(trades) + 1))

    for number, trade in enumerate(trades, start=1):
        assert trade["position"] == number
        assert trade["structure"] in ("NET_DEBIT", "NET_CREDIT")
        assert (trade["side"] == "SELL") is (trade["structure"] == "NET_CREDIT")
        rows = trade["legs"]
        assert [(r["action"], r["right"]) for r in rows] == [
            (x["action"], x["right"]) for x in legs
        ]
        assert {r["expiry"] for r in rows} == {EXPIRY.isoformat()}
        assert all(r["qty"] == trade["qty"] for r in rows)  # every ratio is 1
        # The position's result is exactly the sum of its legs, costs included.
        assert D(trade["gross_pnl"]) == sum(D(r["gross_pnl"]) for r in rows)
        assert D(trade["costs"]) == sum(D(r["costs"]) for r in rows)
        assert D(trade["net_pnl"]) == sum(D(r["net_pnl"]) for r in rows)
        assert D(trade["margin"]) == sum(D(r["margin"]) for r in rows)
        for r in rows:
            assert D(r["costs"]) == D(r["entry_costs"]["total"]) + D(r["exit_costs"]["total"])

    # No entry is taken on the last two days before expiry and every position has left by the
    # end of the window, so the cash change is exactly the sum of the positions' net results.
    metrics = report["metrics"]
    net = sum(D(t["net_pnl"]) for t in trades)
    assert D(metrics["final_equity"]) - D(metrics["initial_capital"]) == net
    assert D(report["costs_itemized"]["total"]) == sum(D(t["costs"]) for t in trades)

    stored = client.get(f"{BACKTESTS}/{run.json()['id']}/trades", headers=auth_headers).json()
    assert [t["costs_json"]["position"] for t in stored] == [t["position"] for t in trades]
    assert len(stored[0]["costs_json"]["legs"]) == len(legs)
    assert stored[0]["costs_json"]["structure"] == trades[0]["structure"]

    again = client.post(BACKTESTS, json=body(f"ver-{name}"), headers=auth_headers)
    assert again.json()["result_sha256"] == run.json()["result_sha256"], "reproducible"


def test_a_net_premium_stop_and_target_end_positions_before_expiry(
    client: TestClient, auth_headers, db: Session, world
):
    doc = held_to_exit(VERTICAL)
    doc["risk"]["stop_loss"] = {"method": "percent", "value": "10"}
    doc["risk"]["target"] = {"method": "percent", "value": "10"}
    store(db, "ver-tight", doc)
    run = client.post(BACKTESTS, json=body("ver-tight"), headers=auth_headers)
    assert run.status_code == 200, run.text
    report = report_of(client, auth_headers, run.json()["id"])
    reasons = {t["exit_reason"].replace(" (gap through)", "") for t in report["trades"]}
    assert {"stop loss hit", "target hit"} <= reasons
    for trade in report["trades"]:
        entry, exit_ = D(trade["entry_price"]), D(trade["exit_price"])
        if trade["exit_reason"] == "target hit":
            assert exit_ >= entry * D("1.1") - D("0.05")
        if trade["exit_reason"] == "stop loss hit":
            assert entry * D("0.9") - D("0.5") <= exit_ <= entry * D("0.9") + D("0.05")


def test_the_lots_field_sizes_the_structure(client: TestClient, auth_headers, db: Session, world):
    store(db, "ver-lots", held_to_exit(VERTICAL))
    run = client.post(BACKTESTS, json=body("ver-lots", lots=3), headers=auth_headers)
    assert run.status_code == 200, run.text
    report = report_of(client, auth_headers, run.json()["id"])
    assert all(t["qty"] == 150 for t in report["trades"])


def test_multi_leg_requests_that_cannot_run_are_refused_with_a_reason(
    client: TestClient, auth_headers, db: Session, world
):
    store(db, "ver-refuse", held_to_exit(VERTICAL))
    wrong_costs = client.post(
        BACKTESTS, json=body("ver-refuse", cost_model="in_equity_intraday_v1"), headers=auth_headers
    )
    assert wrong_costs.status_code == 422 and "in_fno_v1" in wrong_costs.text
    continuous = client.post(
        BACKTESTS, json=body("ver-refuse", contract_mode="continuous"), headers=auth_headers
    )
    assert continuous.status_code == 422
    assert continuous.json()["error"]["code"] == "BACKTEST_REFUSED"
    db.add(
        Instrument(
            id="inst-fut",
            symbol="NIFTY-FUT-X",
            exchange="NFO",
            segment="FUT",
            underlying_symbol="NIFTY",
            expiry_date=EXPIRY,
        )
    )
    db.commit()
    on_future = client.post(BACKTESTS, json=body("ver-refuse", "inst-fut"), headers=auth_headers)
    assert on_future.status_code == 422
    assert "runs on the underlying" in on_future.json()["error"]["message"]
    assert db.scalar(select(func.count()).select_from(BacktestRun)) == 0


# ---------------------------------------------------------------- multi-leg on real candles


DAYS = (date(2026, 10, 26), date(2026, 10, 27), date(2026, 10, 28), date(2026, 10, 29))


def bar_times() -> list[datetime]:
    return [
        datetime.combine(day, datetime.min.time(), tzinfo=UTC)
        + timedelta(hours=3, minutes=45)
        + timedelta(minutes=15 * n)
        for day in DAYS
        for n in range(25)
    ]


def candle(instrument_id: str, ts: datetime, o, h, lo, c) -> Candle:
    return Candle(
        instrument_id=instrument_id,
        timeframe="15m",
        ts_utc=ts,
        open=D(o),
        high=D(h),
        low=D(lo),
        close=D(c),
        volume=Decimal(1000),
        quality_flags="",
    )


def add_contract(db: Session, contract_id: str, right: str, strike: int) -> None:
    db.add(
        Instrument(
            id=contract_id,
            symbol=real_contract_symbol("NIFTY", "OPT", EXPIRY, Decimal(strike), right),
            exchange="NFO",
            segment="OPT",
            underlying_symbol="NIFTY",
            expiry_date=EXPIRY,
            strike=Decimal(strike),
            option_type=right,
            lot_size=75,
            data_source=SCRIP_MASTER_SOURCE,
        )
    )
    db.commit()


def add_premiums(db: Session, contract_id: str, level: int, skip: tuple[int, ...] = ()) -> None:
    for k, ts in enumerate(bar_times()):
        if k not in skip:
            db.add(candle(contract_id, ts, level + k % 3, level + 4, level - 4, level + k % 3))
    db.commit()


@pytest.fixture
def real_world(db: Session, world):
    """The live index stays between 24005 and 24020 (ATM 24000 on every bar), with two real
    NIFTY calls, 24000 and 24100, and a stored bull call spread on them."""
    db.add(
        Instrument(
            id="inst-live",
            symbol="NIFTY-LIVE",
            exchange="NSE",
            segment="IDX",
            underlying_symbol="NIFTY",
            data_source=REAL_LIVE_SOURCE,
        )
    )
    db.commit()
    for k, ts in enumerate(bar_times()):
        close = 24005 + (k % 4) * 5
        open_ = 24005 + ((k - 1) % 4) * 5 if k else close
        db.add(candle("inst-live", ts, open_, max(open_, close) + 2, min(open_, close) - 2, close))
    db.commit()
    add_contract(db, "inst-c24000", "CE", 24000)
    add_contract(db, "inst-c24100", "CE", 24100)
    store(db, "ver-real", held_to_exit(VERTICAL))


def test_real_premiums_are_used_only_when_every_leg_has_real_candles(
    client: TestClient, auth_headers, db: Session, real_world, monkeypatch
):
    import app.options.pricer as pricer_module

    add_premiums(db, "inst-c24000", 120)
    add_premiums(db, "inst-c24100", 70)
    monkeypatch.setattr(
        pricer_module, "bs_price", lambda *a, **k: pytest.fail("the model priced a real run")
    )
    run = client.post(BACKTESTS, json=body("ver-real", "inst-live"), headers=auth_headers)
    assert run.status_code == 200, run.text
    source = run.json()["premium_source"]
    assert source["source"] == "REAL" and source["legs"] == 2
    assert "open and close only" in source["note"]
    report = report_of(client, auth_headers, run.json()["id"])
    snapshot = report["data_snapshot"]
    assert snapshot["premium_source"] == "REAL" and len(snapshot["premium_legs"]) == 2
    assert "open and close only" in report["multi_leg"]["level_test"]
    first = report["trades"][0]
    # Entered at bar 1's stored opens with 5 bps slippage: buy 121 -> 121.10, sell 71 -> 70.95.
    assert [D(r["entry_price"]) for r in first["legs"]] == [D("121.10"), D("70.95")]
    assert [r["symbol"] for r in first["legs"]] == [
        "NIFTY-OPT-2026-10-29-24000-CE",
        "NIFTY-OPT-2026-10-29-24100-CE",
    ]
    again = client.post(BACKTESTS, json=body("ver-real", "inst-live"), headers=auth_headers)
    assert again.json()["result_sha256"] == run.json()["result_sha256"]


def test_one_leg_without_real_candles_keeps_the_model_for_every_leg_and_says_so(
    client: TestClient, auth_headers, db: Session, real_world, monkeypatch
):
    import app.live.premium as live_premium

    add_premiums(db, "inst-c24000", 120)
    doc = held_to_exit([leg("BUY", "CE", "ATM"), leg("BUY", "PE", "ATM")])  # no real put exists
    store(db, "ver-mixed", doc)
    monkeypatch.setattr(
        live_premium.LiveOptionPricer,
        "_bar",
        lambda *a, **k: pytest.fail("a real candle priced a leg of a model run"),
    )
    run = client.post(BACKTESTS, json=body("ver-mixed", "inst-live"), headers=auth_headers)
    assert run.status_code == 200, run.text
    source = run.json()["premium_source"]
    assert source["source"] == "MODEL"
    assert "never priced from different sources" in source["reason"]
    report = report_of(client, auth_headers, run.json()["id"])
    assert "premium_source" not in report["data_snapshot"]
    assert all("-OPT-CE-" in t["legs"][0]["symbol"] for t in report["trades"])  # model symbols


def test_a_real_entry_missing_one_leg_is_skipped_whole_and_a_hole_while_held_refuses_the_run(
    client: TestClient, auth_headers, db: Session, real_world
):
    add_premiums(db, "inst-c24000", 120)
    add_premiums(db, "inst-c24100", 70, skip=(1,))
    run = client.post(BACKTESTS, json=body("ver-real", "inst-live"), headers=auth_headers)
    assert run.status_code == 200, run.text
    report = report_of(client, auth_headers, run.json()["id"])
    skipped = [s for s in report["skipped"] if s["reason"].startswith("REAL_PREMIUM")]
    assert len(skipped) == 1 and "no leg is entered" in skipped[0]["reason"]
    assert datetime.fromisoformat(report["trades"][0]["entry_ts"]) == bar_times()[2]

    db.query(Candle).filter(
        Candle.instrument_id == "inst-c24100", Candle.ts_utc == bar_times()[40]
    ).delete()
    db.commit()
    refused = client.post(BACKTESTS, json=body("ver-real", "inst-live"), headers=auth_headers)
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "BACKTEST_REFUSED"
    assert "never falls back to the model" in refused.json()["error"]["message"]


# ---------------------------------------------------------------- partial exits


@pytest.fixture
def equity(client: TestClient, auth_headers, db: Session, world, csv_dir):
    db.add(Instrument(id="inst-eq", symbol="TESTSYM", exchange="NSE", segment="EQ", name="Test"))
    db.commit()
    write_csv(csv_dir / "TESTSYM_15m.csv", synthetic_bars("TESTSYM", "15m", date(2025, 11, 24), 10))
    job = client.post(
        f"{API}/data/ingest",
        json={
            "source": "csv",
            "instrument_id": "inst-eq",
            "timeframe": "15m",
            "from": "2025-11-01T00:00:00+05:30",
            "to": "2026-01-31T00:00:00+05:30",
        },
        headers=auth_headers,
    ).json()
    assert job["status"] == "SUCCEEDED"


def equity_body(version_id: str) -> dict:
    return body(
        version_id,
        "inst-eq",
        from_ts="2025-11-24T00:00:00+05:30",
        to_ts="2025-12-31T00:00:00+05:30",
        initial_capital="1000000",
        cost_model="in_equity_intraday_v1",
    )


def loose_partial_doc() -> dict:
    doc = partial_doc(
        [
            {"method": "percent", "value": "0.15", "close_percent": "50"},
            {"method": "percent", "value": "0.3", "close_percent": "25"},
        ],
        move_stop_to_entry=True,
    )
    doc["exit"] = copy.deepcopy(NEVER)
    doc["risk"]["stop_loss"] = {"method": "percent", "value": "1"}
    doc["risk"]["target"] = {"method": "percent", "value": "0.6"}
    return doc


def test_a_partial_exit_run_groups_rows_by_position_and_reconciles(
    client: TestClient, auth_headers, db: Session, equity
):
    store(db, "ver-partial", loose_partial_doc())
    run = client.post(BACKTESTS, json=equity_body("ver-partial"), headers=auth_headers)
    assert run.status_code == 200, run.text
    report = report_of(client, auth_headers, run.json()["id"])
    trades, positions = report["trades"], report["positions"]
    assert any(t["exit_reason"] == "partial exit 1" for t in trades)
    assert len(positions) < len(trades), "some position must have more than one row"
    assert "multi_leg" not in report and "legs" not in trades[0]

    by_seq = {t["seq"]: t for t in trades}
    seen: list[int] = []
    for position in positions:
        rows = [by_seq[seq] for seq in position["rows"]]
        seen += position["rows"]
        assert {r["position"] for r in rows} == {position["position"]}
        assert len({r["entry_ts"] for r in rows}) == 1  # one entry, several exits
        assert position["qty"] == sum(r["qty"] for r in rows) == 100
        assert D(position["net_pnl"]) == sum(D(r["net_pnl"]) for r in rows)
        assert D(position["costs"]) == sum(D(r["costs"]) for r in rows)
        partial_rows = [r for r in rows if r["exit_reason"].startswith("partial exit")]
        assert rows[-1] not in partial_rows, "the last row is the remainder's exit"
    assert sorted(seen) == [t["seq"] for t in trades]

    metrics = report["metrics"]
    net = sum(D(t["net_pnl"]) for t in trades)
    assert D(metrics["final_equity"]) - D(metrics["initial_capital"]) == net
    assert D(report["costs_itemized"]["total"]) == sum(D(t["costs"]) for t in trades)

    stored = client.get(f"{BACKTESTS}/{run.json()['id']}/trades", headers=auth_headers).json()
    assert [t["costs_json"]["position"] for t in stored] == [t["position"] for t in trades]
    again = client.post(BACKTESTS, json=equity_body("ver-partial"), headers=auth_headers)
    assert again.json()["result_sha256"] == run.json()["result_sha256"], "reproducible"


def test_a_partial_exit_document_without_reachable_steps_matches_the_plain_document(
    client: TestClient, auth_headers, db: Session, equity
):
    """The partial-exit code changes nothing but the steps: with steps too far to be reached,
    the trades are those of the same document without the block."""
    far = loose_partial_doc()
    far["risk"]["target"] = {"method": "percent", "value": "60"}
    far["risk"]["partial_exits"]["steps"] = [
        {"method": "percent", "value": "40", "close_percent": "50"}
    ]
    plain = copy.deepcopy(far)
    del plain["risk"]["partial_exits"]
    store(db, "ver-far", far)
    store(db, "ver-plain", plain)
    with_steps = client.post(BACKTESTS, json=equity_body("ver-far"), headers=auth_headers)
    without = client.post(BACKTESTS, json=equity_body("ver-plain"), headers=auth_headers)
    one = report_of(client, auth_headers, with_steps.json()["id"])
    two = report_of(client, auth_headers, without.json()["id"])
    assert one["metrics"] == two["metrics"]
    assert [{k: v for k, v in t.items() if k != "position"} for t in one["trades"]] == two["trades"]
    assert "positions" not in two


def test_partial_exits_on_a_single_option_leg(client: TestClient, auth_headers, db: Session, world):
    doc = partial_doc(
        [{"method": "percent", "value": "5", "close_percent": "50"}], move_stop_to_entry=True
    )
    doc["exit"] = copy.deepcopy(NEVER)
    doc["option"] = {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"}
    doc["risk"]["position_sizing"] = {"method": "fixed_qty", "value": "100"}
    doc["risk"]["stop_loss"] = {"method": "percent", "value": "30"}
    doc["risk"]["target"] = {"method": "percent", "value": "40"}
    store(db, "ver-opt-partial", doc)
    run = client.post(BACKTESTS, json=body("ver-opt-partial"), headers=auth_headers)
    assert run.status_code == 200, run.text
    report = report_of(client, auth_headers, run.json()["id"])
    partial_rows = [t for t in report["trades"] if t["exit_reason"] == "partial exit 1"]
    assert partial_rows and all(t["qty"] == 50 for t in partial_rows)
    net = sum(D(t["net_pnl"]) for t in report["trades"])
    metrics = report["metrics"]
    assert D(metrics["final_equity"]) - D(metrics["initial_capital"]) == net


def test_partial_exits_on_the_continuous_futures_series_are_refused(
    client: TestClient, auth_headers, db: Session, world
):
    store(db, "ver-roll", loose_partial_doc())
    r = client.post(
        BACKTESTS, json=body("ver-roll", contract_mode="continuous"), headers=auth_headers
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "BACKTEST_REFUSED"
    assert "continuous futures series" in r.json()["error"]["message"]


def test_a_sweep_still_runs_on_a_version_1_5_document(
    client: TestClient, auth_headers, db: Session, equity
):
    store(db, "ver-sweep", loose_partial_doc())
    r = client.post(
        f"{BACKTESTS}/sweeps",
        json={
            **equity_body("ver-sweep"),
            "parameters": [{"path": "risk.stop_loss.value", "values": ["0.8", "1", "1.2"]}],
        },
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["combinations_ranked"] == 3 and r.json()["combinations_refused"] == 0


# ---------------------------------------------------------------- refusals outside the backtest


FEATURE_DOCS = {"partial exits": loose_partial_doc(), "multi-leg options": held_to_exit(VERTICAL)}


@pytest.mark.parametrize("feature", sorted(FEATURE_DOCS))
def test_paper_trading_refuses_the_feature_with_a_code(
    client: TestClient, auth_headers, db: Session, world, feature
):
    store(db, "ver-feature", FEATURE_DOCS[feature])
    account = client.post(
        f"{API}/paper/accounts", json={"name": "A", "capital": "1000000"}, headers=auth_headers
    ).json()["id"]
    r = client.post(
        f"{API}/paper/deployments",
        json={
            "account_id": account,
            "strategy_version_id": "ver-feature",
            "instrument_id": "inst-nifty",
            "from_ts": FROM,
            "slippage_bps": "5",
        },
        headers=auth_headers,
    )
    assert r.status_code == 422, r.text
    error = r.json()["error"]
    assert error["code"] == "BACKTEST_ONLY_FEATURE"
    assert feature in error["message"] and "paper trading" in error["message"]
    assert error["details"]["features"] == [feature]
    assert db.scalar(select(func.count()).select_from(PaperDeployment)) == 0


@pytest.mark.parametrize("feature", sorted(FEATURE_DOCS))
def test_live_paper_refuses_the_feature_at_creation_and_at_every_step(
    db: Session, user: User, world, feature
):
    store(db, "ver-feature", FEATURE_DOCS[feature])
    account = create_account(db, user, name="Live", capital=Decimal("5000000"))
    with pytest.raises(BacktestOnlyFeature, match="live paper trading") as caught:
        create_deployment(
            db,
            user,
            account_id=account.id,
            strategy_version_id="ver-feature",
            instrument_id="inst-nifty",
            from_ts=FIXED_NOW,
            slippage_bps=Decimal("0"),
            mode="paper-live",
        )
    assert caught.value.code == "BACKTEST_ONLY_FEATURE" and caught.value.http_status == 422
    dsl = StrategyDSL.model_validate(FEATURE_DOCS[feature])
    instrument = db.get(Instrument, "inst-nifty")
    with pytest.raises(BacktestOnlyFeature):
        validate_live_deployment(instrument=instrument, dsl=dsl, contract_mode="specific")

    # A deployment row that should not exist is still refused by the step itself.
    dep = PaperDeployment(
        account_id=account.id,
        strategy_version_id="ver-feature",
        instrument_id="inst-nifty",
        mode="paper-live",
        timeframe="15m",
        from_ts=FIXED_NOW,
        slippage_bps=Decimal("0"),
        cost_model_id="in_fno_v1",
        enabled=True,
        engine_state_json=EngineState().to_json(),
        contract_mode="specific",
        signal_source="rules",
    )
    db.add(dep)
    db.commit()
    with pytest.raises(BacktestOnlyFeature):
        step_live(db, dep, now=FIXED_NOW, halt=None, global_kill=False, rules=QuoteRules())
    dep.mode = "paper"
    db.commit()
    with pytest.raises(BacktestOnlyFeature, match="paper trading"):
        from app.paper.service import step_deployment

        step_deployment(db, user, dep.id)


def test_the_forex_simulator_refuses_the_feature(
    client: TestClient, auth_headers, db: Session, world
):
    ensure_pairs(db)
    pair = next(i for i, _ in list_pairs(db) if i.symbol == "EURUSD")
    store(db, "ver-fx", loose_partial_doc())
    r = client.post(
        BACKTESTS,
        json={
            "strategy_version_id": "ver-fx",
            "instrument_id": pair.id,
            "from_ts": "2020-01-01T00:00:00Z",
            "to_ts": "2100-01-01T00:00:00Z",
            "initial_capital": "500000",
        },
        headers=auth_headers,
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "BACKTEST_ONLY_FEATURE"
    assert "Forex simulator" in r.json()["error"]["message"]


def test_the_refusal_is_a_validation_error_and_older_documents_pass_it():
    from app.strategies.checks_v15 import refuse_backtest_only
    from tests.test_dsl_v15 import base

    assert issubclass(BacktestOnlyFeature, ValidationError)
    refuse_backtest_only(StrategyDSL.model_validate(base("1.4")), "paper trading")
    refuse_backtest_only(StrategyDSL.model_validate(base("1.5")), "paper trading")


def test_a_spread_held_to_expiry_settles_every_leg_at_intrinsic_value_on_the_model(
    client: TestClient, auth_headers, db: Session, world
):
    doc = held_to_exit(VERTICAL)
    doc["risk"]["stop_loss"] = {"method": "percent", "value": "99"}
    del doc["risk"]["target"]
    store(db, "ver-expiry", doc)
    run = client.post(BACKTESTS, json=body("ver-expiry"), headers=auth_headers)
    assert run.status_code == 200, run.text
    report = report_of(client, auth_headers, run.json()["id"])
    (trade,) = report["trades"]
    assert trade["exit_reason"] == "EXPIRY"
    assert datetime.fromisoformat(trade["exit_ts"]).date() == EXPIRY
    for row in trade["legs"]:
        # Intrinsic value: never negative, and a whole number of ticks.
        assert D(row["exit_price"]) >= 0 and D(row["exit_price"]) % D("0.05") == 0
    bought, sold = trade["legs"]
    assert D(bought["exit_price"]) - D(sold["exit_price"]) == D(trade["exit_price"])
    assert 0 <= D(trade["exit_price"]) <= D(sold["strike"]) - D(bought["strike"])
    net = D(trade["net_pnl"])
    assert D(report["metrics"]["final_equity"]) - D(report["metrics"]["initial_capital"]) == net


def test_a_sweep_still_runs_on_a_multi_leg_document(
    client: TestClient, auth_headers, db: Session, world
):
    store(db, "ver-leg-sweep", held_to_exit(VERTICAL))
    r = client.post(
        f"{BACKTESTS}/sweeps",
        json={
            **body("ver-leg-sweep"),
            "parameters": [{"path": "risk.target.value", "values": ["20", "60"]}],
            "split_percent": 50,
        },
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["combinations_ranked"] == 2 and r.json()["combinations_refused"] == 0
