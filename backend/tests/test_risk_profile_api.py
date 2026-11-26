"""Paper risk-profile edits (D66, D49): validated, versioned, and logged as risk events.
The notional cap does not apply to F&O entries; margin and free cash bound them instead."""

from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.db.models import User
from app.paper.risk import RULE_MAX_NOTIONAL, RiskLimits, check_entry

API = "/api/v1/paper"


def _account(client: TestClient, headers: dict) -> str:
    response = client.post(
        f"{API}/accounts", json={"name": "limits", "capital": "1000000"}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _version(client: TestClient, headers: dict, account_id: str) -> int:
    view = client.get(f"{API}/accounts/{account_id}", headers=headers).json()
    return view["risk_profile"]["version"]


def _limits(**overrides) -> dict:
    body = {"max_order_qty": 2000, "max_notional": "5000000", "max_open_positions": 5}
    body.update(overrides)
    return body


def test_an_edit_changes_the_limits_bumps_the_version_and_logs_one_event(
    client: TestClient, auth_headers: dict
):
    account_id = _account(client, auth_headers)
    version = _version(client, auth_headers, account_id)

    response = client.patch(
        f"{API}/accounts/{account_id}/risk-profile",
        json={"expected_version": version, **_limits()},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    profile = response.json()["risk_profile"]
    assert profile["version"] == version + 1
    assert profile["max_order_qty"] == 2000 and profile["max_open_positions"] == 5
    assert Decimal(profile["max_notional"]) == Decimal("5000000")
    events = client.get(f"{API}/accounts/{account_id}/risk-events", headers=auth_headers).json()
    edits = [e for e in events if e["rule"] == "RISK_PROFILE"]
    assert len(edits) == 1 and edits[0]["decision"] == "INFO"
    assert "max_order_qty 1000 -> 2000" in edits[0]["reason"]


def test_an_unchanged_edit_logs_nothing_and_keeps_the_version(
    client: TestClient, auth_headers: dict
):
    account_id = _account(client, auth_headers)
    version = _version(client, auth_headers, account_id)
    response = client.patch(
        f"{API}/accounts/{account_id}/risk-profile",
        json={
            "expected_version": version,
            "max_order_qty": 1000,
            "max_notional": "1000000",
            "max_open_positions": 10,
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["risk_profile"]["version"] == version
    events = client.get(f"{API}/accounts/{account_id}/risk-events", headers=auth_headers).json()
    assert not [e for e in events if e["rule"] == "RISK_PROFILE"]


def test_a_stale_version_is_refused(client: TestClient, auth_headers: dict):
    account_id = _account(client, auth_headers)
    version = _version(client, auth_headers, account_id)
    client.patch(
        f"{API}/accounts/{account_id}/risk-profile",
        json={"expected_version": version, **_limits()},
        headers=auth_headers,
    )
    stale = client.patch(
        f"{API}/accounts/{account_id}/risk-profile",
        json={"expected_version": version, **_limits(max_order_qty=3000)},
        headers=auth_headers,
    )
    assert stale.status_code == 422
    assert "reload" in stale.text


def test_out_of_range_values_are_refused(client: TestClient, auth_headers: dict):
    account_id = _account(client, auth_headers)
    version = _version(client, auth_headers, account_id)
    for bad in (
        _limits(max_notional="0"),
        _limits(max_notional="-5"),
        _limits(max_order_qty=0),
        _limits(max_order_qty=2_000_000),
        _limits(max_open_positions=0),
    ):
        response = client.patch(
            f"{API}/accounts/{account_id}/risk-profile",
            json={"expected_version": version, **bad},
            headers=auth_headers,
        )
        assert response.status_code == 422, bad


def test_another_users_account_is_not_found(client: TestClient, auth_headers: dict, db: Session):
    account_id = _account(client, auth_headers)
    version = _version(client, auth_headers, account_id)
    other = User(email="other@test.local", password_hash="x")
    db.add(other)
    db.commit()
    other_headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}

    response = client.patch(
        f"{API}/accounts/{account_id}/risk-profile",
        json={"expected_version": version, **_limits()},
        headers=other_headers,
    )
    assert response.status_code == 404


def test_the_notional_cap_is_not_applied_to_one_index_futures_lot():
    one_lot_notional = Decimal("50") * Decimal("23471.70")  # 1,173,585: above the old default
    futures = RiskLimits(
        kill_switch=False,
        max_order_qty=1000,
        max_notional=None,  # F&O: margin and free cash bound exposure (D66)
        max_open_positions=10,
        other_open_positions=0,
        lot_size=50,
        margin_required=Decimal("117358.50"),
        free_cash=Decimal("4000000"),
    )
    assert check_entry(futures, 50, one_lot_notional) is None

    equity = RiskLimits(False, 1000, Decimal("1000000"), 10, 0, lot_size=1)
    verdict = check_entry(equity, 50, one_lot_notional)
    assert verdict is not None and verdict.rule == RULE_MAX_NOTIONAL
