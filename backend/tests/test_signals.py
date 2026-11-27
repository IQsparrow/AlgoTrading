"""Signal sources (D96): outside signals are decided at their bar's close, fill at the next open,
and pass every risk check. A rules deployment is unchanged."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.security import create_access_token
from app.db.models import ExternalSignal, Instrument, PaperDeployment, User
from app.signals import service as signal_service
from app.signals.sources import QueuedSignal, QueuedSignals
from tests.test_paper_api import (
    API,
    DAYS,
    PAPER,
    _account,
    _dsl,
    _get,
    _insert,
    _market,
    _step,
    _version,
)

FROM = "2026-01-05T09:15:00+05:30"


def _deploy(client, headers, account_id, version_id, instrument, source="external"):
    response = client.post(
        f"{PAPER}/deployments",
        json={
            "account_id": account_id,
            "strategy_version_id": version_id,
            "instrument_id": instrument.id,
            "from_ts": FROM,
            "slippage_bps": "5",
            "signal_source": source,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _wide_stop_dsl() -> dict:
    """The "always long" rules with a stop too far to be hit and no target, so only an outside
    EXIT (or the end-of-day square-off) closes a position."""
    dsl = _dsl()
    dsl["risk"]["stop_loss"] = {"method": "percent", "value": "50"}
    del dsl["risk"]["target"]
    return dsl


@pytest.fixture
def setup(client, auth_headers, instrument, db):
    """An external-signal deployment of the "always long" strategy over three days of bars."""
    bars = _market()
    _insert(db, instrument, bars)
    account_id = _account(client, auth_headers)
    version_id = _version(client, auth_headers, _wide_stop_dsl())
    dep = _deploy(client, auth_headers, account_id, version_id, instrument)
    return {"bars": bars, "account_id": account_id, "dep": dep, "version_id": version_id}


def _signal(client, headers, dep_id, action, at=None, **extra):
    body = {"action": action, **extra}
    if at is not None:
        body["at"] = at.isoformat()
    return client.post(f"{PAPER}/deployments/{dep_id}/signals", json=body, headers=headers)


def _signals(client, headers, dep_id):
    items = client.get(f"{PAPER}/deployments/{dep_id}/signals", headers=headers).json()["items"]
    return sorted(items, key=lambda s: s["received_at"])


def _same_minute(iso: str, ts) -> bool:
    return datetime.fromisoformat(iso).replace(second=0, microsecond=0) == ts


def _orders(client, headers, account_id):
    return _get(client, headers, f"/accounts/{account_id}/orders")


# ------------------------------------------------------------------ the source itself


def test_a_signal_lands_on_the_bar_during_which_it_arrived():
    bars = _market(days=1)
    queue = QueuedSignals(
        bars,
        [
            QueuedSignal("a", "ENTER_LONG", bars[3].ts + timedelta(minutes=14, seconds=59)),
            QueuedSignal("b", "EXIT", bars[4].ts),
            QueuedSignal("early", "EXIT", bars[0].ts - timedelta(seconds=1)),
        ],
    )
    assert queue.bar_of == {"a": 3, "b": 4} and queue.too_early == ["early"]
    assert queue.long_entry(2) is False and queue.long_entry(3) is True
    assert queue.short_entry(3) is False
    assert queue.long_exit(4) is True and queue.used == {"a", "b"}


def test_an_entry_outside_the_session_is_not_taken():
    bars = _market(days=1)
    queue = QueuedSignals(
        bars,
        [QueuedSignal("a", "ENTER_LONG", bars[3].ts), QueuedSignal("x", "EXIT", bars[3].ts)],
        entries_allowed_at=lambda i: False,
    )
    assert queue.long_entry(3) is False and queue.outside_session == {"a"}
    assert queue.long_exit(3) is True  # exits are never filtered


# ------------------------------------------------------------------ through the engine


def test_an_external_deployment_ignores_the_strategy_rules(client, auth_headers, setup):
    """The strategy would go long on every bar; with no outside signal nothing is traded."""
    summary = _step(client, auth_headers, setup["dep"]["id"])
    assert summary["processed"] > 0
    assert _orders(client, auth_headers, setup["account_id"]) == []


def test_an_entry_signal_fills_at_the_next_bars_open_and_an_exit_closes_it(
    client, auth_headers, setup
):
    bars, dep_id = setup["bars"], setup["dep"]["id"]
    enter = _signal(client, auth_headers, dep_id, "ENTER_LONG", bars[4].ts + timedelta(minutes=7))
    assert enter.status_code == 201 and enter.json()["status"] == "PENDING"
    _signal(client, auth_headers, dep_id, "EXIT", bars[8].ts + timedelta(minutes=1))
    _step(client, auth_headers, dep_id)

    account_id = setup["account_id"]
    orders = sorted(_orders(client, auth_headers, account_id), key=lambda o: o["decided_ts"])
    assert [o["side"] for o in orders][:1] == ["BUY"]
    assert _same_minute(orders[0]["decided_ts"], bars[5].ts)  # decided at bar 4's close
    detail = _get(client, auth_headers, f"/orders/{orders[0]['id']}")
    fills = detail["executions"]
    assert _same_minute(fills[0]["ts_utc"], bars[5].ts)  # filled at the next bar's open
    assert Decimal(fills[0]["price"]) >= bars[5].open  # the open plus slippage
    signals = _signals(client, auth_headers, dep_id)
    assert [s["status"] for s in signals] == ["CONSUMED", "CONSUMED"]
    assert signals[0]["bar_ts"].startswith(bars[4].ts.isoformat()[:16])
    sells = [o for o in orders if o["side"] == "SELL"]
    assert len(sells) == 1 and _same_minute(sells[0]["decided_ts"], bars[9].ts)  # bar 8's close
    sold = _get(client, auth_headers, f"/orders/{sells[0]['id']}")["executions"]
    assert _same_minute(sold[0]["ts_utc"], bars[9].ts)  # filled at bar 9's open


def test_no_look_ahead_a_signal_does_not_fill_before_its_bar_closes(
    client, auth_headers, instrument, db
):
    bars = _market()
    _insert(db, instrument, bars[:6])  # bars 0..5: bar 5 has no successor yet
    account_id = _account(client, auth_headers)
    version_id = _version(client, auth_headers, _dsl())
    dep_id = _deploy(client, auth_headers, account_id, version_id, instrument)["id"]
    _signal(client, auth_headers, dep_id, "ENTER_LONG", bars[5].ts + timedelta(minutes=2))
    _step(client, auth_headers, dep_id)
    assert _orders(client, auth_headers, account_id) == []
    assert _signals(client, auth_headers, dep_id)[0]["status"] == "PENDING"

    for bar in bars[6:8]:
        _insert(db, instrument, [bar])
    _step(client, auth_headers, dep_id)
    orders = _orders(client, auth_headers, account_id)
    assert len(orders) == 1 and _same_minute(orders[0]["decided_ts"], bars[6].ts)
    assert _signals(client, auth_headers, dep_id)[0]["status"] == "CONSUMED"


def test_signals_that_do_not_fit_the_position_are_ignored(client, auth_headers, setup):
    bars, dep_id = setup["bars"], setup["dep"]["id"]
    _signal(client, auth_headers, dep_id, "EXIT", bars[2].ts)  # flat: nothing to exit
    _signal(client, auth_headers, dep_id, "ENTER_LONG", bars[4].ts)
    _signal(client, auth_headers, dep_id, "ENTER_LONG", bars[5].ts)  # entry order already pending
    _step(client, auth_headers, dep_id)
    statuses = [(s["action"], s["status"]) for s in _signals(client, auth_headers, dep_id)]
    assert statuses[0] == ("EXIT", "IGNORED")
    assert statuses[1] == ("ENTER_LONG", "CONSUMED")
    buys = [o for o in _orders(client, auth_headers, setup["account_id"]) if o["side"] == "BUY"]
    buys.sort(key=lambda o: o["decided_ts"])
    assert len(buys) >= 1 and _same_minute(buys[0]["decided_ts"], bars[5].ts)


def test_the_kill_switch_still_blocks_an_outside_entry(client, auth_headers, setup):
    bars, dep_id, account_id = setup["bars"], setup["dep"]["id"], setup["account_id"]
    on = client.post(
        f"{PAPER}/accounts/{account_id}/kill-switch", json={"enabled": True}, headers=auth_headers
    )
    assert on.status_code == 200, on.text
    _signal(client, auth_headers, dep_id, "ENTER_LONG", bars[4].ts)
    _step(client, auth_headers, dep_id)
    assert _orders(client, auth_headers, account_id) == []
    events = _get(client, auth_headers, f"/accounts/{account_id}/risk-events")
    assert any(e["rule"] == "KILL_SWITCH" for e in events)
    assert _signals(client, auth_headers, dep_id)[0]["status"] == "CONSUMED"


def test_a_backdated_signal_for_a_processed_bar_expires(client, auth_headers, setup):
    bars, dep_id = setup["bars"], setup["dep"]["id"]
    _step(client, auth_headers, dep_id)  # every bar is processed
    _signal(client, auth_headers, dep_id, "ENTER_LONG", bars[4].ts)
    _signal(client, auth_headers, dep_id, "ENTER_LONG", DAYS[0] - timedelta(days=1))
    _step(client, auth_headers, dep_id)
    reasons = {s["status_reason"] for s in _signals(client, auth_headers, dep_id)}
    assert reasons == {
        "its bar had already been processed",
        "received before the deployment's first bar",
    }
    assert _orders(client, auth_headers, setup["account_id"]) == []


def test_a_rules_deployment_is_unchanged_and_refuses_outside_signals(
    client, auth_headers, instrument, db
):
    _insert(db, instrument, _market())
    account_id = _account(client, auth_headers)
    version_id = _version(client, auth_headers, _dsl())
    dep = _deploy(client, auth_headers, account_id, version_id, instrument, source="rules")
    assert dep["signal_source"] == "rules" and dep["signal_webhook_enabled"] is False
    refused = _signal(client, auth_headers, dep["id"], "ENTER_LONG")
    assert refused.status_code == 422
    token = client.post(f"{PAPER}/deployments/{dep['id']}/signal-token", headers=auth_headers)
    assert token.status_code == 422
    _step(client, auth_headers, dep["id"])
    assert len(_orders(client, auth_headers, account_id)) > 0  # the rules still trade


# ------------------------------------------------------------------ intake rules


def test_intake_validation(client, auth_headers, setup, db):
    dep_id = setup["dep"]["id"]
    assert _signal(client, auth_headers, dep_id, "BUY").status_code == 422
    future = setup["bars"][0].ts + timedelta(days=4000)
    assert _signal(client, auth_headers, dep_id, "EXIT", future).status_code == 422
    first = _signal(client, auth_headers, dep_id, "EXIT", dedupe_key="abc")
    again = _signal(client, auth_headers, dep_id, "EXIT", dedupe_key="abc")
    assert first.json()["id"] == again.json()["id"]
    assert len(db.scalars(select(ExternalSignal)).all()) == 1


def test_an_index_cannot_be_shorted(client, auth_headers, db):
    index = Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", name="index")
    db.add(index)
    db.commit()
    _insert(db, index, _market())
    account_id = _account(client, auth_headers)
    version_id = _version(client, auth_headers, _dsl())
    dep_id = _deploy(client, auth_headers, account_id, version_id, index)["id"]
    assert _signal(client, auth_headers, dep_id, "ENTER_SHORT").status_code == 422
    assert _signal(client, auth_headers, dep_id, "ENTER_LONG").status_code == 201


def test_another_user_cannot_send_list_or_get_a_token(client, auth_headers, setup, db):
    other = User(email="other@local", password_hash="x")
    db.add(other)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    dep_id = setup["dep"]["id"]
    assert _signal(client, headers, dep_id, "EXIT").status_code == 404
    assert client.get(f"{PAPER}/deployments/{dep_id}/signals", headers=headers).status_code == 404
    path = f"{PAPER}/deployments/{dep_id}/signal-token"
    assert client.post(path, headers=headers).status_code == 404
    assert client.delete(path, headers=headers).status_code == 404


def test_webhook_token_is_shown_once_stored_hashed_and_can_be_revoked(
    client, auth_headers, setup, db
):
    dep_id = setup["dep"]["id"]
    issued = client.post(f"{PAPER}/deployments/{dep_id}/signal-token", headers=auth_headers).json()
    token = issued["token"]
    assert issued["webhook_path"] == "/api/v1/signals/webhook" and len(token) >= 40
    row = db.get(PaperDeployment, dep_id)
    db.refresh(row)
    assert row.signal_token_hash == signal_service.hash_token(token) and token not in str(
        row.signal_token_hash
    )
    listed = client.get(f"{PAPER}/accounts/{setup['account_id']}/deployments", headers=auth_headers)
    assert token not in listed.text and '"signal_webhook_enabled":true' in listed.text

    hook = f"{API}/signals/webhook"
    sent = client.post(hook, json={"token": token, "action": "EXIT", "id": "tv-1", "extra": 1})
    assert sent.status_code == 202 and sent.json()["accepted"] is True
    repeat = client.post(hook, json={"token": token, "action": "EXIT", "id": "tv-1"})
    assert repeat.json()["signal_id"] == sent.json()["signal_id"]
    stored = db.scalar(select(ExternalSignal))
    assert stored.source == "webhook" and stored.status == "PENDING"

    bad = client.post(hook, json={"token": "x" * 43, "action": "EXIT"})
    assert bad.status_code == 404
    assert client.post(hook, json={"token": token, "action": "SELL"}).status_code == 422
    backdated = client.post(
        hook, json={"token": token, "action": "EXIT", "at": "2020-01-01T00:00:00Z"}
    )
    assert backdated.status_code == 202  # `at` is ignored: the server clock is used
    newest = db.scalars(select(ExternalSignal).order_by(ExternalSignal.created_at.desc())).first()
    assert newest.received_at.year >= 2026

    rotated = client.post(
        f"{PAPER}/deployments/{dep_id}/signal-token", headers=auth_headers
    ).json()["token"]
    assert rotated != token
    assert client.post(hook, json={"token": token, "action": "EXIT"}).status_code == 404
    revoke = client.delete(f"{PAPER}/deployments/{dep_id}/signal-token", headers=auth_headers)
    assert revoke.status_code == 204
    assert client.post(hook, json={"token": rotated, "action": "EXIT"}).status_code == 404


def test_a_flood_of_signals_is_refused(client, auth_headers, setup):
    dep_id = setup["dep"]["id"]
    codes = [
        _signal(client, auth_headers, dep_id, "EXIT").status_code
        for _ in range(signal_service.MAX_PER_MINUTE + 1)
    ]
    assert codes[:-1] == [201] * signal_service.MAX_PER_MINUTE and codes[-1] == 429


def test_a_signal_after_the_last_stored_bar_says_it_is_waiting(client, auth_headers, setup):
    bars, dep_id = setup["bars"], setup["dep"]["id"]
    inside = _signal(client, auth_headers, dep_id, "ENTER_LONG", bars[4].ts + timedelta(minutes=1))
    assert inside.json()["waiting_for_bars"] is False and inside.json()["waiting_note"] == ""
    now = _signal(client, auth_headers, dep_id, "EXIT").json()  # the server clock, past all bars
    assert now["waiting_for_bars"] is True and "newer bars" in now["waiting_note"]
    assert now["last_bar_ts"].startswith(bars[-1].ts.isoformat()[:16])
    _step(client, auth_headers, dep_id)
    by_action = {s["action"]: s for s in _signals(client, auth_headers, dep_id)}
    assert by_action["ENTER_LONG"]["waiting_for_bars"] is False  # decided
    assert by_action["EXIT"]["status"] == "PENDING" and by_action["EXIT"]["waiting_for_bars"]
