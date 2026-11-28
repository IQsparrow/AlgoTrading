"""Parameter sweep (D108): caps, in-memory variants, the in-sample / out-of-sample split, ranking,
overfitting warnings, a reproducible hash, and isolation between users."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.backtest import sweep as sweep_module
from app.backtest.sweep import MAX_COMBINATIONS, MAX_PARAMETERS, MAX_VALUES, _warnings
from app.core.security import create_access_token
from app.db.models import BacktestRun, BacktestSweep, StrategyVersion, User
from tests.test_backtest_api import BACKTESTS, FROM, TO, _body, _dsl, _ingest, _version
from tests.test_fx_backtest import _pair, _stored_dsl

SWEEPS = f"{BACKTESTS}/sweeps"
STOP = "risk.stop_loss.value"
TARGET = "risk.target.value"
SIZE = "risk.position_sizing.value"
ENTRY_CONST = "entry.conditions[0].right.const"


def _param(path: str, *values) -> dict:
    return {"path": path, "values": list(values)}


def _indicator_dsl() -> dict:
    doc = _dsl()
    doc["indicators"] = [{"id": "ema_fast", "type": "EMA", "params": {"period": 9}}]
    doc["entry"]["conditions"][0] = {
        "type": "compare",
        "left": "close",
        "op": ">",
        "right": "ema_fast",
    }
    return doc


@pytest.fixture
def setup(client: TestClient, auth_headers, instrument, csv_dir):
    _ingest(client, auth_headers, instrument, csv_dir)
    version_id = _version(client, auth_headers, _dsl())

    def post(parameters: list[dict], **overrides):
        body = {**_body(version_id, instrument), "parameters": parameters, **overrides}
        return client.post(SWEEPS, json=body, headers=auth_headers)

    post.version_id = version_id
    post.instrument = instrument
    return post


def test_sweep_runs_every_combination_and_ranks_on_the_in_sample_part(setup, db: Session):
    versions_before = db.scalar(select(func.count()).select_from(StrategyVersion))
    stored_before = db.get(StrategyVersion, setup.version_id).dsl_json

    r = setup([_param(STOP, "1", "1.5", "2"), _param(TARGET, 1, 2)])
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["combinations_tried"] == 6 and len(body["rows"]) == 6
    assert body["combinations_ranked"] == 6 and body["combinations_refused"] == 0
    assert body["rank_by"] == "net_return" and body["higher_is_better"] is True
    assert "6 combinations were tried" in body["notes"][0]
    assert {tuple(row["params"].items()) for row in body["rows"]} == {
        ((STOP, s), (TARGET, t)) for s in ("1", "1.5", "2") for t in (1, 2)
    }
    assert [row["rank"] for row in body["rows"]] == [1, 2, 3, 4, 5, 6]
    assert sorted(row["out_of_sample_rank"] for row in body["rows"]) == [1, 2, 3, 4, 5, 6]
    in_sample = [Decimal(row["in_sample"]["net_return"]) for row in body["rows"]]
    assert in_sample == sorted(in_sample, reverse=True), "ranked best first, in-sample only"
    assert len(set(in_sample)) > 1, "the grid must change the result, or the sweep proves nothing"
    for row in body["rows"]:
        assert row["refused"] is None
        for part in ("in_sample", "out_of_sample"):
            assert len(row[part]["result_sha256"]) == 64
            assert isinstance(row[part]["trades"], int)
            assert isinstance(row[part]["net_return"], str), "money and ratios stay strings"
    assert body["best_in_sample"] == {
        "index": body["rows"][0]["index"],
        "params": body["rows"][0]["params"],
    }
    first_parameter = {"path": STOP, "values": ["1", "1.5", "2"], "stored_value": "1.5"}
    assert body["parameters"][0] == first_parameter

    # The stored version is untouched, no version was added and no backtest run was stored.
    db.expire_all()
    assert db.get(StrategyVersion, setup.version_id).dsl_json == stored_before
    assert db.scalar(select(func.count()).select_from(StrategyVersion)) == versions_before
    assert db.scalar(select(func.count()).select_from(BacktestRun)) == 0
    assert db.scalar(select(func.count()).select_from(BacktestSweep)) == 1


def test_sweep_hash_is_reproducible_and_the_stored_sweep_reads_back(
    setup, client: TestClient, auth_headers
):
    grid = [_param(STOP, "1", "2"), _param(TARGET, 1, 2)]
    first = setup(grid).json()
    second = setup(grid).json()
    assert len(first["result_sha256"]) == 64
    assert first["result_sha256"] == second["result_sha256"]
    assert first["id"] != second["id"]
    assert first["rows"] == second["rows"]

    other = setup([_param(STOP, "1", "2.5"), _param(TARGET, 1, 2)]).json()
    assert other["result_sha256"] != first["result_sha256"]

    read = client.get(f"{SWEEPS}/{first['id']}", headers=auth_headers)
    assert read.status_code == 200 and read.json() == first
    listed = client.get(SWEEPS, headers=auth_headers).json()
    assert [row["id"] for row in listed].count(first["id"]) == 1
    assert "rows" not in listed[0] and listed[0]["combinations_tried"] == 4


def test_each_part_is_the_normal_backtest_of_that_variant_over_that_window(
    setup, client: TestClient, auth_headers
):
    """The sweep uses the existing engine: the stored values over each part give the hash a plain
    backtest gives for the same window."""
    body = setup([_param(STOP, "1.5", "1"), _param(TARGET, "2")]).json()
    split = datetime.fromisoformat(body["split"]["split_ts"])
    row = next(r for r in body["rows"] if r["params"] == {STOP: "1.5", TARGET: "2"})

    def plain(**window) -> dict:
        r = client.post(
            BACKTESTS,
            json=_body(setup.version_id, setup.instrument, **window),
            headers=auth_headers,
        )
        assert r.status_code == 200, r.text
        return r.json()

    out = plain(from_ts=split.isoformat())
    assert row["out_of_sample"]["result_sha256"] == out["result_sha256"]
    assert row["out_of_sample"]["trades"] == out["metrics"]["number_of_trades"]
    inside = plain(to_ts=(split - timedelta(microseconds=1)).isoformat())
    assert row["in_sample"]["result_sha256"] == inside["result_sha256"]


def test_split_by_percent_lands_on_an_ist_day_start_and_parts_do_not_overlap(setup):
    body = setup([_param(STOP, "1", "2")], split_percent=50).json()
    split = body["split"]
    assert split["mode"] == "percent" and split["percent"] == 50
    at = datetime.fromisoformat(split["split_ts"])
    assert at.astimezone(UTC).strftime("%H:%M:%S") == "18:30:00", "00:00 IST"
    assert datetime.fromisoformat(FROM) < at < datetime.fromisoformat(TO)
    assert split["in_sample"]["to_ts"] == split["out_of_sample"]["from_ts"] == split["split_ts"]
    assert split["in_sample"]["bars"] > 0 and split["out_of_sample"]["bars"] > 0
    assert (split["in_sample"]["bars"], split["out_of_sample"]["bars"]) == (125, 125), (
        "half of the 250 stored bars, not half of the wider requested range"
    )

    default = setup([_param(STOP, "1", "2")]).json()
    assert default["split"]["percent"] == 70, "a sweep always holds data out"


def test_split_by_date_is_used_as_given_and_bad_splits_are_refused(setup):
    at = "2025-11-28T00:00:00+05:30"
    body = setup([_param(STOP, "1", "2")], split_ts=at).json()
    assert body["split"]["mode"] == "date"
    assert datetime.fromisoformat(body["split"]["split_ts"]) == datetime.fromisoformat(at)
    # 24-27 Nov in-sample (4 sessions), the rest out of sample.
    assert body["split"]["in_sample"]["bars"] == 100

    both = setup([_param(STOP, "1")], split_ts=at, split_percent=50)
    assert both.status_code == 422 and "not both" in both.json()["error"]["message"]
    outside = setup([_param(STOP, "1")], split_ts="2026-06-01T00:00:00+05:30")
    assert outside.status_code == 422 and "inside the range" in outside.json()["error"]["message"]
    for percent in (5, 95):
        r = setup([_param(STOP, "1")], split_percent=percent)
        assert r.status_code == 422 and "between 10 and 90" in r.json()["error"]["message"]
    empty_side = setup([_param(STOP, "1")], split_ts="2025-12-20T00:00:00+05:30")
    assert empty_side.status_code == 422, "no candles out of sample: the sweep is refused"
    assert empty_side.json()["error"]["code"] == "BACKTEST_REFUSED"


def test_caps_are_refused_with_a_clear_message(setup, db: Session):
    assert (MAX_PARAMETERS, MAX_VALUES, MAX_COMBINATIONS) == (3, 10, 100)

    four = setup(
        [_param(STOP, "1"), _param(TARGET, "2"), _param(SIZE, "5"), _param(ENTRY_CONST, "0")]
    )
    assert four.status_code == 422
    assert "at most 3 parameters" in four.json()["error"]["message"]

    eleven = setup([_param(SIZE, *range(1, 12))])
    assert eleven.status_code == 422
    assert "at most 10 values" in eleven.json()["error"]["message"]

    big = setup(
        [
            _param(STOP, "1", "2", "3", "4", "5"),
            _param(TARGET, 1, 2, 3, 4, 5),
            _param(SIZE, 1, 2, 3, 4, 5),
        ]
    )
    assert big.status_code == 422
    message = big.json()["error"]["message"]
    assert "125 combinations" in message and "at most 100" in message

    assert setup([]).status_code == 422
    assert setup([_param(STOP)]).status_code == 422
    assert db.scalar(select(func.count()).select_from(BacktestSweep)) == 0

    at_the_cap = setup([_param(SIZE, *range(1, 11)), _param(TARGET, *range(1, 11))])
    assert at_the_cap.status_code == 200, at_the_cap.text
    assert at_the_cap.json()["combinations_tried"] == 100


def test_values_and_paths_are_checked_before_anything_runs(setup):
    as_float = setup([_param(STOP, 1.5)])
    assert as_float.status_code == 422, "a float never reaches a rule document"
    assert setup([_param(STOP, True)]).status_code == 422
    assert setup([_param(STOP, "1e3")]).status_code == 422
    assert setup([_param(STOP, "abc")]).status_code == 422

    for path in ("context.timeframe", "meta.name", "risk.stop_loss.method", "option.moneyness"):
        r = setup([_param(path, "5m")])
        assert r.status_code == 422, path
        assert "cannot be swept" in r.json()["error"]["message"]

    missing = setup([_param("indicators.nope.params.period", 5)])
    assert missing.status_code == 422
    assert "no value at that path" in missing.json()["error"]["message"]
    assert setup([_param("risk.max_daily_loss", "500")]).status_code == 422, "not in this version"
    assert setup([_param("entry.conditions[3].right.const", "1")]).status_code == 422

    twice = setup([_param(STOP, "1", "1.0")])
    assert twice.status_code == 422 and "listed twice" in twice.json()["error"]["message"]
    same_path = setup([_param(STOP, "1"), _param(STOP, "2")])
    assert same_path.status_code == 422

    unknown_metric = setup([_param(STOP, "1")], rank_by="luck")
    assert unknown_metric.status_code == 422


def test_a_refused_variant_is_reported_in_its_row_and_the_rest_still_run(setup):
    body = setup([_param(STOP, "1", "150", "2")]).json()
    assert body["combinations_tried"] == 3
    assert body["combinations_ranked"] == 2 and body["combinations_refused"] == 1
    refused = [row for row in body["rows"] if row["refused"]]
    assert len(refused) == 1 and refused[0]["params"] == {STOP: "150"}
    assert refused[0]["refused"]["stage"] == "validation"
    assert "percent stop must be at most 100" in refused[0]["refused"]["reason"]
    assert refused[0]["rank"] is None and refused[0]["in_sample"] is None
    assert body["rows"][-1] is refused[0], "refused rows come after the ranked ones"
    assert [row["rank"] for row in body["rows"][:2]] == [1, 2]
    assert "COMBINATIONS_REFUSED" in [w["code"] for w in body["warnings"]]


def test_a_variant_the_simulator_refuses_is_reported_in_its_row(setup, monkeypatch):
    calls = {"n": 0}
    real_part = sweep_module._part

    def flaky(report):
        calls["n"] += 1
        if calls["n"] == 2:  # the first combination's out-of-sample part
            raise sweep_module.BacktestRefused("no bars to simulate")
        return real_part(report)

    monkeypatch.setattr(sweep_module, "_part", flaky)
    body = setup([_param(STOP, "1", "2")]).json()
    refused = next(row for row in body["rows"] if row["refused"])
    assert refused["refused"] == {"stage": "out_of_sample", "reason": "no bars to simulate"}
    assert refused["in_sample"] is None and refused["rank"] is None
    assert body["combinations_ranked"] == 1


def test_indicator_settings_and_rule_constants_can_be_swept(
    client: TestClient, auth_headers, instrument, csv_dir
):
    _ingest(client, auth_headers, instrument, csv_dir)
    version_id = _version(client, auth_headers, _indicator_dsl())
    path = "indicators.ema_fast.params.period"

    def post(parameters):
        body = {**_body(version_id, instrument), "parameters": parameters}
        return client.post(SWEEPS, json=body, headers=auth_headers)

    body = post([_param(path, 3, 20), _param("exit.conditions[0].right.const", "1000000", "1")])
    assert body.status_code == 200, body.text
    rows = body.json()["rows"]
    assert len(rows) == 4 and all(row["refused"] is None for row in rows)
    assert len({row["in_sample"]["result_sha256"] for row in rows}) > 1
    assert body.json()["parameters"][0]["stored_value"] == 9

    as_text = post([_param(path, "5")])
    assert as_text.status_code == 422
    assert "whole numbers" in as_text.json()["error"]["message"]
    invalid = post([_param(path, 5, 0)]).json()
    assert [row["refused"]["stage"] for row in invalid["rows"] if row["refused"]] == ["validation"]


def test_rank_by_drawdown_puts_the_smallest_first(setup):
    body = setup([_param(STOP, "1", "2", "3")], rank_by="max_drawdown").json()
    assert body["higher_is_better"] is False
    values = [Decimal(row["in_sample"]["max_drawdown"]) for row in body["rows"]]
    assert values == sorted(values)


def _row(index: int, rank: int, oos_rank: int, inside: str, outside: str, trades: int = 5) -> dict:
    def part(value: str, count: int) -> dict:
        return {"net_return": Decimal(value), "trades": count}

    return {
        "index": index,
        "rank": rank,
        "out_of_sample_rank": oos_rank,
        "params": {STOP: str(index)},
        "in_sample": part(inside, 5),
        "out_of_sample": part(outside, trades),
        "refused": None,
    }


def test_warns_when_the_best_in_sample_result_does_poorly_out_of_sample():
    rows = [
        _row(1, 1, 4, "0.20", "-0.05"),
        _row(2, 2, 1, "0.10", "0.08"),
        _row(3, 3, 2, "0.05", "0.04"),
        _row(4, 4, 3, "0.01", "0.01"),
    ]
    best, warnings = _warnings(rows, "net_return", 4)
    assert best is rows[0]
    codes = [w["code"] for w in warnings]
    assert codes == ["OUT_OF_SAMPLE_LOSS", "OUT_OF_SAMPLE_MUCH_WORSE", "OUT_OF_SAMPLE_RANK_LOW"]
    assert "lost money out of sample" in warnings[0]["message"]
    assert "ranks 4 of 4" in warnings[2]["message"]

    untested = [_row(1, 1, 1, "0.20", "0", trades=0), _row(2, 2, 2, "0.10", "0.09")]
    _, warnings = _warnings(untested, "net_return", 2)
    assert [w["code"] for w in warnings] == ["OUT_OF_SAMPLE_NO_TRADES", "OUT_OF_SAMPLE_MUCH_WORSE"]

    holds_up = [_row(1, 1, 1, "0.20", "0.18"), _row(2, 2, 2, "0.10", "0.09")]
    assert _warnings(holds_up, "net_return", 2)[1] == []

    refused = {**_row(3, 0, 0, "0", "0"), "rank": None, "refused": {"stage": "validation"}}
    _, warnings = _warnings([*holds_up, refused], "net_return", 3)
    assert warnings[0]["code"] == "COMBINATIONS_REFUSED" and "1 of 3" in warnings[0]["message"]
    best, warnings = _warnings([refused], "net_return", 1)
    assert best is None and warnings[-1]["code"] == "NOTHING_RAN"


def test_sweeps_are_private_to_their_owner(setup, client: TestClient, auth_headers, db: Session):
    mine = setup([_param(STOP, "1", "2")]).json()
    other = User(email="other@local", password_hash="x", role="member")
    db.add(other)
    db.commit()
    theirs = {"Authorization": f"Bearer {create_access_token(other.id)}"}

    assert client.get(f"{SWEEPS}/{mine['id']}", headers=theirs).status_code == 404
    assert client.get(SWEEPS, headers=theirs).json() == []
    body = {**_body(setup.version_id, setup.instrument), "parameters": [_param(STOP, "1")]}
    stolen = client.post(SWEEPS, json=body, headers=theirs)
    assert stolen.status_code == 404, "another user's strategy version cannot be swept"
    assert client.get(f"{SWEEPS}/{mine['id']}", headers=auth_headers).status_code == 200
    assert client.get(SWEEPS).status_code == 401
    assert client.post(SWEEPS, json=body).status_code == 401
    assert client.get(f"{SWEEPS}/missing", headers=auth_headers).status_code == 404


def test_sweep_routes_do_not_shadow_backtest_runs(setup, client: TestClient, auth_headers):
    limits = client.get(f"{SWEEPS}/limits", headers=auth_headers)
    assert limits.status_code == 200
    assert limits.json()["max_combinations"] == 100
    assert {m["metric"] for m in limits.json()["rank_by"]} >= {"net_return", "max_drawdown"}
    run = client.post(
        BACKTESTS, json=_body(setup.version_id, setup.instrument), headers=auth_headers
    ).json()
    assert client.get(f"{BACKTESTS}/{run['id']}", headers=auth_headers).json()["id"] == run["id"]
    assert run["premium_source"] is None, "not an option run"


def test_a_forex_pair_sweeps_with_its_fx_options(client: TestClient, auth_headers, db: Session):
    eurusd = _pair(db)
    version_id = _version(client, auth_headers, _stored_dsl())
    body = {
        "strategy_version_id": version_id,
        "instrument_id": eurusd.id,
        "from_ts": "2020-01-01T00:00:00Z",
        "to_ts": "2100-01-01T00:00:00Z",
        "initial_capital": "500000",
        "fx": {"account_currency": "INR", "leverage": "50"},
        "parameters": [_param(STOP, "0.3", "0.6"), _param(TARGET, 1, 2)],
        "split_ts": None,
        "split_percent": None,
    }
    r = client.post(SWEEPS, json=body, headers=auth_headers)
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["combinations_ranked"] == 4
    assert result["instrument_data_source"] == "fx_synthetic", "synthetic data stays labelled"
    assert result["config"]["fx"] == {"account_currency": "INR", "leverage": "50"}
    assert result["config"]["cost_model"]["model_id"] == "fx_sim_v1"
    assert sum(row["in_sample"]["trades"] for row in result["rows"]) > 0
    again = client.post(SWEEPS, json=body, headers=auth_headers).json()
    assert again["result_sha256"] == result["result_sha256"]

    wrong = client.post(
        SWEEPS, json={**body, "fx": {"leverage": 12.5}}, headers=auth_headers
    )
    assert wrong.status_code == 422
