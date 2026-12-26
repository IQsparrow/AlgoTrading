"""Rule document 1.7: order-flow conditions (OF-1001)."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.errors import NotFoundError
from app.db.models import User
from app.mt5.bots import load_strategy
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import build_values, condition_met
from app.strategies.orderflow import (
    METRICS,
    OrderFlowUnsupported,
    catalogue,
    orderflow_conditions,
    refuse_orderflow,
)
from app.strategies.templates import list_templates
from app.strategies.validator import validate_dsl

STACKED = {
    "type": "orderflow",
    "metric": "stacked_imbalance",
    "params": {"side": "BUY", "row": 10, "ratio": 3, "min_qty": "0.5"},
}
DELTA = {"type": "orderflow", "metric": "delta", "op": ">=", "value": "1.5"}


def flow(metric: str, op: str | None = None, value: str | None = None, **params) -> dict:
    """A condition with the metric's own defaults."""
    known = METRICS[metric]
    cond: dict = {"type": "orderflow", "metric": metric}
    cond["params"] = {p.id: p.default for p in known.params} | params
    if known.kind == "number":
        cond |= {"op": op or ">", "value": value or known.start}
    return cond


def doc(*conditions: dict, timeframe="5m", **more) -> dict:
    return {
        "dsl_schema_version": "1.7",
        "meta": {"name": "flow"},
        "context": {"timeframe": timeframe},
        "indicators": [],
        "entry": {"type": "group", "op": "AND", "conditions": list(conditions)},
        "exit": {"type": "group", "op": "OR", "conditions": [flow("delta", "<", "0")]},
        "risk": {
            "position_sizing": {"method": "percent_capital", "value": "10"},
            "stop_loss": {"method": "percent", "value": "1"},
        },
    } | more


def paths(raw: dict) -> list[str]:
    return [e.path for e in validate_dsl(raw).errors]


def test_a_document_with_nested_groups_round_trips():
    inner = {"type": "group", "op": "OR", "conditions": [STACKED, flow("wall_age", side="ASK")]}
    raw = doc(DELTA, inner, {"type": "compare", "left": "close", "op": ">", "right": "open"})
    found = validate_dsl(raw)
    assert found.valid, found.errors
    assert found.dsl is not None
    stored = found.dsl.model_dump(mode="json")
    again = StrategyDSL.model_validate(json.loads(json.dumps(stored)))
    assert again == found.dsl and again.model_dump(mode="json") == stored
    assert [path for path, _ in orderflow_conditions(again)] == [
        "entry.conditions[0]",
        "entry.conditions[1].conditions[0]",
        "entry.conditions[1].conditions[1]",
        "exit.conditions[0]",
    ]


def test_older_documents_are_stored_as_before():
    """The same bytes, so the same hash. The digests are of the code before 1.7. A template that
    came later (1.8, D157) is a new document, not an older one."""
    older = [t for t in list_templates() if t["dsl_json"]["dsl_schema_version"] != "1.8"]
    for template in older:
        raw = template["dsl_json"]
        dumped = StrategyDSL.model_validate(raw).model_dump(mode="json")
        assert "orderflow" not in json.dumps(dumped) and dumped["dsl_schema_version"] != "1.7"
    text = json.dumps(
        [StrategyDSL.model_validate(t["dsl_json"]).model_dump(mode="json") for t in older],
        sort_keys=True,
    )
    assert hashlib.sha256(text.encode()).hexdigest() == TEMPLATES_BEFORE


@pytest.mark.parametrize("version", ["1.0", "1.1", "1.2", "1.3", "1.4", "1.5", "1.6"])
def test_older_versions_refuse_the_condition_by_path(version):
    group = {"type": "group", "op": "OR", "conditions": [STACKED]}
    raw = doc(DELTA, group) | {"dsl_schema_version": version}
    assert {"entry.conditions[0]", "entry.conditions[1].conditions[0]"} <= set(paths(raw))
    with pytest.raises(ValueError):
        StrategyDSL.model_validate(raw)


def test_a_1_7_document_may_use_what_came_before():
    raw = doc(DELTA)
    raw["context"] |= {"market_sessions": ["london"], "exit_time": "15:00"}
    raw |= {
        "short_entry": {"type": "group", "op": "AND", "conditions": [flow("delta", "<")]},
        "short_exit": {"type": "group", "op": "AND", "conditions": [flow("delta", ">")]},
    }
    assert validate_dsl(raw).valid, validate_dsl(raw).errors


def test_every_metric_is_valid_with_its_defaults():
    for metric in METRICS:
        found = validate_dsl(doc(flow(metric)))
        assert found.valid, (metric, found.errors)
    assert {m["id"] for m in catalogue()} == set(METRICS)
    assert json.loads(json.dumps(catalogue()))[0]["low"] == "-1000000"


@pytest.mark.parametrize(
    ("cond", "where"),
    [
        (DELTA | {"metric": "spoofing"}, "metric"),
        (DELTA | {"params": {"side": "BUY"}}, "params.side"),
        (DELTA | {"op": None}, "op"),
        (DELTA | {"value": None}, "value"),
        (STACKED | {"op": ">", "value": "1"}, "op"),
        (STACKED | {"params": {"side": "BUY", "row": 10, "ratio": 3}}, "params.min_qty"),
        (STACKED | {"params": STACKED["params"] | {"row": 7}}, "params.row"),
        (STACKED | {"params": STACKED["params"] | {"row": "10"}}, "params.row"),
        (STACKED | {"params": STACKED["params"] | {"min_qty": "-1"}}, "params.min_qty"),
        (STACKED | {"params": STACKED["params"] | {"min_qty": "NaN"}}, "params.min_qty"),
        (flow("dom_imbalance", value="1.5"), "value"),
        (flow("volume_percentile", value="101"), "value"),
    ],
)
def test_a_wrong_condition_is_named_by_its_path(cond, where):
    assert f"entry.conditions[0].{where}" in paths(doc(cond))


@pytest.mark.parametrize("params", [{"row": True}, {"row": 1.5}, {"row": [1]}, {"row": None}])
def test_parameters_are_whole_numbers_or_words(params):
    assert not validate_dsl(doc(STACKED | {"params": STACKED["params"] | params})).valid


def test_what_does_not_go_with_order_flow():
    assert "context.timeframe" in paths(doc(DELTA, timeframe="1d"))
    partial = doc(DELTA)
    partial["risk"]["partial_exits"] = [{"at_r": "1", "percent": 50}]
    assert "risk.partial_exits" in paths(partial)
    option = doc(DELTA, option={"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"})
    assert any(p.startswith("option") for p in paths(option))


def test_an_engine_without_order_flow_refuses_and_never_reads_it_as_false():
    dsl = StrategyDSL.model_validate(doc(DELTA, STACKED))
    with pytest.raises(OrderFlowUnsupported) as caught:
        refuse_orderflow(dsl, "paper trading")
    assert caught.value.code == "ORDERFLOW_UNSUPPORTED" and caught.value.http_status == 422
    assert caught.value.details["metrics"] == ["delta", "stacked_imbalance"]
    with pytest.raises(ValueError, match="without order-flow data"):
        condition_met(dsl.entry, build_values(dsl, []), 0)
    plain = list_templates()[0]["dsl_json"]
    refuse_orderflow(StrategyDSL.model_validate(plain), "paper trading")


def test_every_engine_that_refuses_signal_models_refuses_this_too():
    app = Path(__file__).parents[1] / "app"
    called = {}
    for name in ("refuse_signal_model", "refuse_orderflow"):
        called[name] = {
            path.relative_to(app).as_posix(): len(found)
            for path in app.rglob("*.py")
            if (found := re.findall(rf"^ +{name}\(dsl, ", path.read_text(), re.M))
        }
    assert called["refuse_signal_model"].items() <= called["refuse_orderflow"].items()
    assert {"mt5/bots.py", "api/strategies.py"} <= set(called["refuse_orderflow"])


def saved(client, headers, raw: dict) -> SimpleNamespace:
    made = client.post("/api/v1/strategies", json={"name": "Flow"}, headers=headers).json()
    url = f"/api/v1/strategies/{made['id']}/versions"
    answer = client.post(url, json={"dsl_json": raw}, headers=headers)
    assert answer.status_code == 200, answer.text
    return SimpleNamespace(strategy=made["id"], version=answer.json()["id"], url=url)


def test_the_routes_refuse_it(client, auth_headers, db, instrument):
    mine = saved(client, auth_headers, doc(DELTA))
    listed = client.get(mine.url, headers=auth_headers).json()[0]
    assert listed["dsl_json"]["entry"]["conditions"][0]["metric"] == "delta"

    def code(answer) -> str:
        assert answer.status_code == 422, answer.text
        return answer.json()["error"]["code"]

    signals = f"{mine.url}/1/signals?instrument_id={instrument.id}"
    assert code(client.get(signals, headers=auth_headers)) == "ORDERFLOW_UNSUPPORTED"
    account = client.post(
        "/api/v1/paper/accounts", json={"name": "A", "capital": "100000"}, headers=auth_headers
    )
    deployment = {
        "strategy_version_id": mine.version,
        "instrument_id": instrument.id,
        "account_id": account.json()["id"],
        "from_ts": "2026-06-01T03:45:00Z",
    }
    refused = client.post("/api/v1/paper/deployments", json=deployment, headers=auth_headers)
    assert code(refused) == "ORDERFLOW_UNSUPPORTED"
    owner = db.query(User).filter(User.role == "owner").first()
    with pytest.raises(OrderFlowUnsupported):
        load_strategy(db, owner, mine.version)
    with pytest.raises(NotFoundError):
        load_strategy(db, owner, "none")


def test_the_key_is_the_same_for_the_same_figure():
    a = StrategyDSL.model_validate(doc(flow("wall_age", ">", "1", side="BID", min_score=40)))
    b = copy.deepcopy(a.entry.conditions[0])
    params = {"min_score": 40, "side": "BID"}
    assert b.model_copy(update={"params": params, "op": "<"}).key == a.entry.conditions[0].key


TEMPLATES_BEFORE = "8242e40136831be96d5658d19ac44a57b3709512dc00f6c92350a96f097315d3"
