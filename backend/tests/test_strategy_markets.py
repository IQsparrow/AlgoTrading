"""Which side of the app a strategy is listed on (app/strategies/markets.py)."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.strategies.markets import sides_of
from app.strategies.templates import list_templates

API = "/api/v1"
TEMPLATES = {t["id"]: t["dsl_json"] for t in list_templates()}


def _plain(**changes: Any) -> dict[str, Any]:
    """A rule on the price alone, with no trading hours: it can run anywhere."""
    raw = copy.deepcopy(TEMPLATES["ema_cross_rsi"])
    raw["dsl_schema_version"] = "1.5"
    raw["context"] = {"timeframe": "15m"}
    for path, value in changes.items():
        at = raw
        *parents, last = path.split("__")
        for key in parents:
            at = at[key]
        at[last] = value
    return raw


OPTION = {"underlying": "SPOT", "right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"}
LEG = {"action": "BUY", "right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK", "ratio": 1}


def test_an_option_strategy_is_never_offered_on_forex_even_if_it_was_run_there():
    single = copy.deepcopy(TEMPLATES["synthetic_atm_call"])
    assert sides_of(single) == ["india"]
    single["context"] = {"timeframe": "15m"}
    assert sides_of(single, {"forex"}) == ["india"]
    assert sides_of(TEMPLATES["premium_breakout"], {"forex"}) == ["india"]


def test_spreads_and_partial_exits_are_indian():
    legs = [LEG, {**LEG, "action": "SELL", "moneyness": "ATM+2"}]
    assert sides_of(_plain(options=legs)) == ["india"]
    steps = {"steps": [{"method": "percent", "value": "1", "close_percent": "50"}]}
    assert sides_of(_plain(risk__partial_exits=steps)) == ["india"]


def test_forex_sessions_make_it_forex():
    assert sides_of(_plain(context__market_sessions=["london"]), {"india"}) == ["forex"]


@pytest.mark.parametrize(
    ("start", "end", "sides"),
    [
        ("09:15", "15:15", ["india"]),
        ("09:15", "15:30", ["india"]),
        ("12:30", "21:30", ["india", "forex"]),
        ("06:00", "15:00", ["india", "forex"]),
    ],
)
def test_nse_hours_make_it_indian(start: str, end: str, sides: list[str]):
    assert sides_of(_plain(context__session_filter={"start": start, "end": end})) == sides


def test_rules_that_say_nothing_follow_where_it_was_run():
    assert sides_of(_plain()) == ["india", "forex"]
    assert sides_of(_plain(), {"india"}) == ["india"]
    assert sides_of(_plain(), {"forex"}) == ["forex"]
    assert sides_of(_plain(), {"forex", "india"}) == ["india", "forex"]


def test_nothing_saved_or_unreadable_is_kept_on_both_sides():
    assert sides_of(None) == ["india", "forex"]
    assert sides_of({"dsl_schema_version": "0.1"}) == ["india", "forex"]


def test_the_list_uses_the_newest_version(client: TestClient, auth_headers):
    made = client.post(f"{API}/strategies", json={"name": "A"}, headers=auth_headers).json()
    assert made["markets"] == ["india", "forex"]

    def listed() -> list[str]:
        return client.get(f"{API}/strategies", headers=auth_headers).json()[0]["markets"]

    def save(raw: dict[str, Any]) -> None:
        r = client.post(
            f"{API}/strategies/{made['id']}/versions", json={"dsl_json": raw}, headers=auth_headers
        )
        assert r.status_code == 200, r.text

    assert listed() == ["india", "forex"]
    save(_plain(context__market_sessions=["london"]))
    assert listed() == ["forex"]
    save(TEMPLATES["premium_breakout"])
    assert listed() == ["india"]


def test_every_template_is_for_the_indian_side(client: TestClient, auth_headers):
    found = client.get(f"{API}/strategy-templates", headers=auth_headers).json()
    assert {t["id"]: t["markets"] for t in found} == {i: ["india"] for i in TEMPLATES}
