"""Real option premiums in a backtest (D108, closes D72).

Fixture candles only: `data/fno` holds no exchange files, so nothing here is real market data.
The tests prove the path: one premium source per run, decided before the first bar; a model run
keeps the hash it had before D108; a hole in the real premiums is never filled by the model.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.backtest.service as backtest_service
import app.options.pricer as pricer_module
import app.options.run as options_run
from app.db.models import BacktestRun, Candle, Instrument, Strategy, StrategyVersion, User
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE, real_contract_symbol
from tests.test_option_backtest_api import BACKTESTS, FIXED_NOW, FROM, TO, _atm_ce_dsl

SWEEPS = f"{BACKTESTS}/sweeps"
EXPIRY = date(2026, 10, 29)  # Thursday: the NIFTY weekly expiry inside the window
STRIKE = Decimal("24000")
DAYS = (date(2026, 10, 26), date(2026, 10, 27), date(2026, 10, 28), date(2026, 10, 29))
BARS_PER_DAY = 25  # 09:15 to 15:15 IST at 15m
SESSION_OPEN_UTC = timedelta(hours=3, minutes=45)  # 09:15 IST

# Hashes of the same requests on the commit before D108 (fixed ids, pinned clock). A run that
# uses the model must still give exactly these.
MODEL_HASH_SYNTHETIC_INDEX = "06480a99b34aa73c9efaf63b5558694ea57ba1877aa4dada9eec352867918ea5"
MODEL_HASH_LIVE_INDEX = "ae4b5ac82044a5dc9368b454cd0e998358b1e4e27720a2ea54e64a502e6f9422"


def _bar_times() -> list[datetime]:
    return [
        datetime.combine(day, datetime.min.time(), tzinfo=UTC)
        + SESSION_OPEN_UTC
        + timedelta(minutes=15 * n)
        for day in DAYS
        for n in range(BARS_PER_DAY)
    ]


def _index_close(k: int) -> Decimal:
    """Stays between 24005 and 24020, so the ATM strike is 24000 on every bar."""
    return Decimal(24005 + (k % 4) * 5)


def _premium_open(k: int) -> Decimal:
    """Nothing like a model price: flat near 120 until expiry."""
    return Decimal(120 + k % 3)


def _candle(instrument_id: str, ts: datetime, o: Decimal, h: Decimal, lo: Decimal, c: Decimal):
    return Candle(
        instrument_id=instrument_id,
        timeframe="15m",
        ts_utc=ts,
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=Decimal(1000),
        quality_flags="",
    )


def _add_index_candles(db: Session, index_id: str) -> None:
    for k, ts in enumerate(_bar_times()):
        close = _index_close(k)
        open_ = _index_close(k - 1) if k else close
        db.add(_candle(index_id, ts, open_, max(open_, close) + 2, min(open_, close) - 2, close))
    db.commit()


def _add_premium_candles(db: Session, contract_id: str, *, skip: tuple[int, ...] = ()) -> None:
    for k, ts in enumerate(_bar_times()):
        if k in skip:
            continue
        open_ = _premium_open(k)
        db.add(_candle(contract_id, ts, open_, open_ + 1, open_ - 1, open_))
    db.commit()


@pytest.fixture
def world(db: Session, user: User, monkeypatch):
    """The live index, one real NIFTY call, a plain synthetic index and a stored ATM-call strategy,
    all with fixed ids so result hashes can be compared with the commit before D108."""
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
            Instrument(
                id="inst-call",
                symbol=real_contract_symbol("NIFTY", "OPT", EXPIRY, STRIKE, "CE"),
                exchange="NFO",
                segment="OPT",
                underlying_symbol="NIFTY",
                expiry_date=EXPIRY,
                strike=STRIKE,
                option_type="CE",
                lot_size=75,
                data_source=SCRIP_MASTER_SOURCE,
            ),
            Strategy(id="strat-1", user_id=user.id, name="atm ce"),
            StrategyVersion(
                id="ver-opt",
                strategy_id="strat-1",
                version_int=1,
                dsl_json=_atm_ce_dsl(),
                dsl_schema_version="1.2",
            ),
        ]
    )
    db.commit()


def _body(instrument_id: str = "inst-live", version_id: str = "ver-opt") -> dict:
    return {
        "strategy_version_id": version_id,
        "instrument_id": instrument_id,
        "from_ts": FROM,
        "to_ts": TO,
        "initial_capital": "5000000",
        "slippage_bps": "5",
        "cost_model": "in_fno_v1",
    }


def _run(client: TestClient, headers, instrument_id: str = "inst-live", **kwargs):
    return client.post(BACKTESTS, json=_body(instrument_id, **kwargs), headers=headers)


def _report(client: TestClient, headers, run_id: str) -> dict:
    return client.get(f"{BACKTESTS}/{run_id}/report", headers=headers).json()


def test_real_premiums_fill_and_mark_the_leg_when_real_candles_exist(
    client: TestClient, auth_headers, db: Session, world
):
    _add_index_candles(db, "inst-live")
    _add_premium_candles(db, "inst-call")

    r = _run(client, auth_headers)
    assert r.status_code == 200, r.text
    run = r.json()
    source = run["premium_source"]
    assert source["source"] == "REAL"
    assert source["underlying_series"] == "NIFTY-LIVE"
    assert source["contracts_with_candles"] == 1 and source["premium_bars"] == 100
    assert "No model price is used" in source["note"]

    snapshot = run["data_snapshot"]
    assert snapshot["premium_source"] == "REAL"
    assert snapshot["underlying_data_source"] == REAL_LIVE_SOURCE
    assert len(snapshot["premium_candles_sha256"]) == 64
    assert snapshot["bars_in_range"] == 100, "the signal bars are the stored index candles"

    report = _report(client, auth_headers, run["id"])
    assert report["premium_source"]["source"] == "REAL"
    trades = report["trades"]
    assert len(trades) == 1
    times = _bar_times()
    # Decided on the first bar, filled at the next bar's REAL open (121) plus 5 bps, tick up.
    assert datetime.fromisoformat(trades[0]["entry_ts"]) == times[1]
    assert Decimal(trades[0]["entry_price"]) == Decimal("121.10")
    # Held to expiry and settled at intrinsic value from the real index close (24020 - 24000).
    assert trades[0]["exit_reason"] == "EXPIRY"
    assert datetime.fromisoformat(trades[0]["exit_ts"]) == times[-1]
    assert _index_close(99) - STRIKE == Decimal(20)
    assert Decimal("19.90") <= Decimal(trades[0]["exit_price"]) <= Decimal(20)

    # Marked from the real close: equity at the end of the fill bar is cash plus qty x 121.
    qty = trades[0]["qty"]
    equity = {datetime.fromisoformat(p["ts"]): Decimal(p["equity"]) for p in report["equity_curve"]}
    buy_costs = Decimal(trades[0]["buy_costs"]["total"])
    marked = Decimal("5000000") - buy_costs + qty * (_premium_open(1) - Decimal("121.10"))
    assert equity[times[1]] == marked
    assert equity[times[2]] - equity[times[1]] == qty * (_premium_open(2) - _premium_open(1))

    again = _run(client, auth_headers).json()
    assert again["result_sha256"] == run["result_sha256"], "a real-premium run is reproducible"
    listed = client.get(BACKTESTS, headers=auth_headers).json()
    assert {row["premium_source"]["source"] for row in listed} == {"REAL"}


def test_a_real_run_never_calls_the_model_or_the_synthetic_underlying(
    client: TestClient, auth_headers, db: Session, world, monkeypatch
):
    _add_index_candles(db, "inst-live")
    _add_premium_candles(db, "inst-call")

    def forbidden(*args, **kwargs):
        raise AssertionError("a real-premium run touched the model or synthetic data")

    monkeypatch.setattr(pricer_module, "bs_price", forbidden)
    monkeypatch.setattr(options_run, "underlying_rows", forbidden)
    r = _run(client, auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["premium_source"]["source"] == "REAL"
    assert r.json()["metrics"]["number_of_trades"] == 1


def test_a_changed_premium_candle_changes_the_hash(
    client: TestClient, auth_headers, db: Session, world
):
    _add_index_candles(db, "inst-live")
    _add_premium_candles(db, "inst-call")
    before = _run(client, auth_headers).json()
    candle = db.scalar(
        select(Candle).where(Candle.instrument_id == "inst-call", Candle.ts_utc == _bar_times()[90])
    )
    candle.high = candle.high + 1  # no fill or mark reads this value
    db.commit()
    after = _run(client, auth_headers).json()
    assert after["metrics"] == before["metrics"]
    assert after["result_sha256"] != before["result_sha256"], "the premiums are part of the hash"


def test_model_runs_keep_the_hash_they_had_before(
    client: TestClient, auth_headers, db: Session, world
):
    synthetic = _run(client, auth_headers, "inst-nifty")
    assert synthetic.status_code == 200, synthetic.text
    run = synthetic.json()
    assert run["result_sha256"] == MODEL_HASH_SYNTHETIC_INDEX
    assert run["premium_source"]["source"] == "MODEL"
    assert "not a real index series" in run["premium_source"]["reason"]
    assert "not exchange prices" in run["premium_source"]["label"]
    report = _report(client, auth_headers, run["id"])
    assert "premium_source" not in report["data_snapshot"], "the hashed report is unchanged"

    live = _run(client, auth_headers).json()
    assert live["result_sha256"] == MODEL_HASH_LIVE_INDEX
    assert live["premium_source"]["source"] == "MODEL"
    assert "NIFTY-LIVE has no stored 15m candles" in live["premium_source"]["reason"]


def test_missing_real_premiums_keep_the_model_for_the_whole_run_and_say_so(
    client: TestClient, auth_headers, db: Session, world
):
    """Real index candles alone are not enough. The whole run stays on the model and the synthetic
    underlying, exactly as before: the stored index candles are not read."""
    _add_index_candles(db, "inst-live")
    run = _run(client, auth_headers).json()
    assert run["premium_source"]["source"] == "MODEL"
    assert "no real NIFTY option contract has stored 15m candles" in run["premium_source"]["reason"]
    assert run["result_sha256"] == MODEL_HASH_LIVE_INDEX

    # Premiums for the other right do not count for a call strategy.
    db.add(
        Instrument(
            id="inst-put",
            symbol=real_contract_symbol("NIFTY", "OPT", EXPIRY, STRIKE, "PE"),
            exchange="NFO",
            segment="OPT",
            underlying_symbol="NIFTY",
            expiry_date=EXPIRY,
            strike=STRIKE,
            option_type="PE",
            data_source=SCRIP_MASTER_SOURCE,
        )
    )
    db.commit()
    _add_premium_candles(db, "inst-put")
    run = _run(client, auth_headers).json()
    assert run["premium_source"]["source"] == "MODEL"
    assert run["result_sha256"] == MODEL_HASH_LIVE_INDEX


def test_an_entry_without_a_real_premium_is_skipped_not_priced_by_the_model(
    client: TestClient, auth_headers, db: Session, world, monkeypatch
):
    _add_index_candles(db, "inst-live")
    _add_premium_candles(db, "inst-call", skip=(1,))
    monkeypatch.setattr(
        pricer_module, "bs_price", lambda *a, **k: pytest.fail("the model priced a real run")
    )
    r = _run(client, auth_headers)
    assert r.status_code == 200, r.text
    report = _report(client, auth_headers, r.json()["id"])
    times = _bar_times()
    skipped = [s for s in report["skipped"] if s["reason"].startswith("REAL_PREMIUM")]
    assert len(skipped) == 1
    assert datetime.fromisoformat(skipped[0]["ts"]) == times[1]
    assert "entry not taken" in skipped[0]["reason"]
    # The next decision fills one bar later, again at the real open.
    assert datetime.fromisoformat(report["trades"][0]["entry_ts"]) == times[2]
    assert Decimal(report["trades"][0]["entry_price"]) == Decimal("122.10")


def test_a_hole_while_a_position_is_held_refuses_the_run_instead_of_falling_back(
    client: TestClient, auth_headers, db: Session, world
):
    _add_index_candles(db, "inst-live")
    _add_premium_candles(db, "inst-call", skip=(40,))
    r = _run(client, auth_headers)
    assert r.status_code == 422, r.text
    error = r.json()["error"]
    assert error["code"] == "BACKTEST_REFUSED"
    assert "no real premium for NIFTY-OPT-2026-10-29-24000-CE" in error["message"]
    assert "never falls back to the model" in error["message"]
    assert db.scalar(select(func.count()).select_from(BacktestRun)) == 0


def _pinned_version(db: Session) -> None:
    doc = _atm_ce_dsl()
    doc.pop("option")
    doc["dsl_schema_version"] = "1.0"
    db.add(
        StrategyVersion(
            id="ver-pinned",
            strategy_id="strat-1",
            version_int=2,
            dsl_json=doc,
            dsl_schema_version="1.0",
        )
    )
    db.commit()


def test_a_real_option_contract_backtests_on_its_own_candles(
    client: TestClient, auth_headers, db: Session, world
):
    _pinned_version(db)
    _add_premium_candles(db, "inst-call")

    no_index = _run(client, auth_headers, "inst-call", version_id="ver-pinned")
    assert no_index.status_code == 200, no_index.text
    assert no_index.json()["premium_source"]["source"] == "MODEL"
    assert "NIFTY-LIVE has no stored 15m candles" in no_index.json()["premium_source"]["reason"]

    _add_index_candles(db, "inst-live")
    real = _run(client, auth_headers, "inst-call", version_id="ver-pinned")
    assert real.status_code == 200, real.text
    assert real.json()["premium_source"]["source"] == "REAL"
    report = _report(client, auth_headers, real.json()["id"])
    assert Decimal(report["trades"][0]["entry_price"]) == Decimal("121.10")
    assert real.json()["result_sha256"] != no_index.json()["result_sha256"]


def test_a_sweep_uses_one_premium_source_on_both_sides_of_the_split(
    client: TestClient, auth_headers, db: Session, world
):
    _add_index_candles(db, "inst-live")
    _add_premium_candles(db, "inst-call", skip=tuple(range(50)))  # premiums from 28 Oct only
    body = {
        **_body(),
        "parameters": [{"path": "risk.stop_loss.value", "values": ["80", "90"]}],
        "split_ts": "2026-10-28T00:00:00+05:30",
    }
    mixed = client.post(SWEEPS, json=body, headers=auth_headers)
    assert mixed.status_code == 422, mixed.text
    assert "different premium sources" in mixed.json()["error"]["message"]
    assert mixed.json()["error"]["details"]["in_sample"]["source"] == "MODEL"
    assert mixed.json()["error"]["details"]["out_of_sample"]["source"] == "REAL"

    _add_premium_candles(db, "inst-call", skip=tuple(range(50, 100)))  # now the first two days too
    real = client.post(SWEEPS, json=body, headers=auth_headers)
    assert real.status_code == 200, real.text
    assert real.json()["premium_source"]["source"] == "REAL"
    assert real.json()["combinations_ranked"] == 2
