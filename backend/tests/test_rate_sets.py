"""Owner-editable, versioned charge and margin rates (D97)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.backtest.costs import IN_EQUITY_INTRADAY_V1, equity_cost_model
from app.core.security import create_access_token
from app.db.models import User
from app.fno import rate_sets, rates
from app.fno.costs import fno_cost_model
from app.fno.margin import margin_model_from_config

API = "/api/v1"
VALUES = {
    "brokerage_flat_inr": "10",
    "stt_fut_sell": "0.0002",
    "equity_intraday": {"brokerage_cap": "15"},
    "margin_pct": {"NIFTY": "0.11", "DEFAULT": "0.2"},
}


@pytest.fixture(autouse=True)
def builtin_rates_before_and_after():
    rates.apply_rate_set(None)
    yield
    rates.apply_rate_set(None)


@pytest.fixture
def member_headers(db) -> dict[str, str]:
    member = User(email="member@local", password_hash="x")
    db.add(member)
    db.commit()
    return {"Authorization": f"Bearer {create_access_token(member.id)}"}


def _create(client, headers, **overrides):
    body = {"label": "Flattrade Nov 2026", "values": VALUES, "rates_as_of": "2026-11-28"}
    body.update(overrides)
    return client.post(f"{API}/rate-sets", json=body, headers=headers)


def _activate(client, headers, set_id, reviewed=False):
    return client.post(
        f"{API}/rate-sets/{set_id}/activate", json={"reviewed": reviewed}, headers=headers
    )


# ------------------------------------------------------------------ the rates module


def test_builtin_rates_match_the_original_models_and_carry_no_tag():
    assert equity_cost_model("in_equity_intraday_v1") == IN_EQUITY_INTRADAY_V1
    assert equity_cost_model("something_else") is None
    assert "rate_set" not in fno_cost_model("FUT").to_json()
    assert "rate_set" not in IN_EQUITY_INTRADAY_V1.to_json()
    meta = rates.rates_meta()
    assert meta["status"] == "RATES_TO_REVIEW" and meta["rate_set"] is None


def test_applying_a_set_changes_costs_margin_and_the_tag_then_resets():
    before = fno_cost_model("FUT").leg("SELL", Decimal("1000000"))
    rates.apply_rate_set(VALUES, version=3, label="Mine", as_of="2026-11-28", reviewed=True)
    model = fno_cost_model("FUT")
    after = model.leg("SELL", Decimal("1000000"))
    assert (before.brokerage, after.brokerage) == (Decimal("20.00"), Decimal("10.00"))
    assert (before.stt, after.stt) == (Decimal("100.00"), Decimal("200.00"))
    assert model.to_json()["rate_set"] == "v3 Mine"
    assert model.rates_status == "REVIEWED" and model.rates_as_of == "2026-11-28"
    equity = equity_cost_model("in_equity_intraday_v1")
    assert equity.brokerage_cap == Decimal("15") and equity.to_json()["rate_set"] == "v3 Mine"
    assert equity.stt_sell_rate == IN_EQUITY_INTRADAY_V1.stt_sell_rate  # untouched rates stay
    margin = margin_model_from_config()
    assert margin.required(Decimal("1000"), "NIFTY") == Decimal("110.00")
    assert margin.required(Decimal("1000"), "BANKNIFTY") == Decimal("200.00")  # DEFAULT applies
    assert rates.rate("gst") == Decimal("0.18")  # not in the set: built-in value
    assert rates.strike_step("NIFTY") == Decimal("50")  # market structure is not editable

    rates.apply_rate_set(None)
    assert fno_cost_model("FUT").leg("SELL", Decimal("1000000")) == before
    assert equity_cost_model("in_equity_intraday_v1") == IN_EQUITY_INTRADAY_V1


@pytest.mark.parametrize(
    "values",
    [
        {"lot_size": {"NIFTY": 1}},  # market structure cannot be edited
        {"iv": "0.5"},
        {"gst": "1.5"},  # a fraction above 1
        {"gst": "-0.1"},
        {"gst": 0.18},  # a float is refused
        {"gst": "abc"},
        {"brokerage_flat_inr": "1000001"},
        {"equity_intraday": {"unknown": "1"}},
        {"equity_intraday": "x"},
        {"margin_pct": {"NIFTY": "0.1"}},  # no DEFAULT
        {"margin_pct": {"DEFAULT": "0"}},
        {"margin_pct": {"nifty": "0.1", "DEFAULT": "0.1"}},
    ],
)
def test_bad_values_are_refused(values):
    assert rates.rate_set_problems(values)
    with pytest.raises(ValueError):
        rates.apply_rate_set(values, version=1, label="x")
    assert rates.rates_meta()["rate_set"] is None  # nothing was applied


# ------------------------------------------------------------------ the API


def test_anyone_can_read_rates_but_only_the_owner_manages_sets(
    client, auth_headers, member_headers
):
    read = client.get(f"{API}/rates", headers=member_headers)
    assert read.status_code == 200
    body = read.json()
    assert body["values"] == body["builtin_values"] and body["rate_set"] is None
    keys = {f["key"] for f in body["fields"]}
    assert {"brokerage_flat_inr", "gst", "brokerage_cap", "margin_pct"} <= keys
    assert client.get(f"{API}/rate-sets", headers=member_headers).status_code == 200
    assert _create(client, member_headers).status_code == 403
    assert client.post(f"{API}/rate-sets/use-builtin", headers=member_headers).status_code == 403
    assert client.get(f"{API}/rates").status_code == 401


def test_draft_edit_activate_and_history(client, auth_headers):
    created = _create(client, auth_headers)
    assert created.status_code == 201
    first = created.json()
    assert (first["version"], first["status"]) == (1, "DRAFT")
    assert client.get(f"{API}/rates", headers=auth_headers).json()["rate_set"] is None  # not yet

    patched = client.patch(
        f"{API}/rate-sets/{first['id']}",
        json={"values": {**VALUES, "gst": "0.2"}, "note": "from the broker sheet"},
        headers=auth_headers,
    )
    assert patched.status_code == 200 and patched.json()["values"]["gst"] == "0.2"

    active = _activate(client, auth_headers, first["id"], reviewed=True)
    assert active.status_code == 200 and active.json()["status"] == "ACTIVE"
    now = client.get(f"{API}/rates", headers=auth_headers).json()
    assert now["rate_set"] == {"version": 1, "label": "Flattrade Nov 2026"}
    assert now["status"] == "REVIEWED" and now["rates_as_of"] == "2026-11-28"
    assert now["values"]["gst"] == "0.2" and now["values"]["brokerage_flat_inr"] == "10"
    assert now["builtin_values"]["gst"] == "0.18"

    # A set in force cannot be edited, deleted or activated again.
    path = f"{API}/rate-sets/{first['id']}"
    assert client.patch(path, json={"label": "x"}, headers=auth_headers).status_code == 422
    assert client.delete(path, headers=auth_headers).status_code == 422
    assert _activate(client, auth_headers, first["id"]).status_code == 422

    # A new set replaces it; the old one is kept as history; the review warning returns.
    second = _create(client, auth_headers, label="Dhan Dec 2026", values={"gst": "0.19"}).json()
    assert second["version"] == 2
    _activate(client, auth_headers, second["id"])
    listed = client.get(f"{API}/rate-sets", headers=auth_headers).json()["items"]
    assert [(s["version"], s["status"]) for s in listed] == [(2, "ACTIVE"), (1, "ARCHIVED")]
    later = client.get(f"{API}/rates", headers=auth_headers).json()
    assert later["status"] == "RATES_TO_REVIEW" and later["values"]["gst"] == "0.19"
    assert later["values"]["brokerage_flat_inr"] == "20"  # set 1's change is gone

    back = client.post(f"{API}/rate-sets/use-builtin", headers=auth_headers)
    assert back.status_code == 200 and back.json()["rate_set"] is None
    final = client.get(f"{API}/rates", headers=auth_headers).json()
    assert final["values"] == final["builtin_values"]


def test_create_and_update_validation(client, auth_headers):
    assert _create(client, auth_headers, values={"lot_size": {"NIFTY": 1}}).status_code == 422
    assert _create(client, auth_headers, label="   ").status_code == 422
    assert _create(client, auth_headers, rates_as_of="not a date").status_code == 422
    draft = _create(client, auth_headers).json()
    bad = client.patch(
        f"{API}/rate-sets/{draft['id']}", json={"values": {"gst": "9"}}, headers=auth_headers
    )
    assert bad.status_code == 422 and "gst" in bad.text
    assert client.delete(f"{API}/rate-sets/{draft['id']}", headers=auth_headers).status_code == 204
    missing = client.patch(f"{API}/rate-sets/missing", json={}, headers=auth_headers)
    assert missing.status_code == 404


def test_the_active_set_is_loaded_at_startup(db, user):
    row = rate_sets.create_draft(
        db, user, label="Stored", values={"gst": "0.2"}, rates_as_of=date(2026, 11, 28)
    )
    rate_sets.activate(db, row.id, reviewed=False)
    rates.apply_rate_set(None)  # a fresh process starts on the built-in rates
    assert rates.rate("gst") == Decimal("0.18")
    loaded = rate_sets.load_active(db)
    assert loaded is not None and loaded.version == 1
    assert rates.rate("gst") == Decimal("0.2")
    rate_sets.use_builtin(db)
    assert rate_sets.load_active(db) is None and rates.rate("gst") == Decimal("0.18")


def test_a_backtest_report_records_the_rate_set_that_produced_it():
    rates.apply_rate_set({"gst": "0.2"}, version=7, label="Audit", as_of="2026-11-28")
    assert fno_cost_model("OPT").to_json()["rate_set"] == "v7 Audit"
    assert fno_cost_model("OPT").to_json()["gst_rate"] == "0.2"
