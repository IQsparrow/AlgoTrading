"""Routes and alerts of walls and structure (OF-902, OF-903)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.alerts.service import AlertService, set_alerts
from app.core.security import create_access_token
from app.db.models import User
from app.orderflow import preference
from app.orderflow import service as orderflow_service
from app.orderflow.adapters.mock import MOCK_INSTRUMENT
from app.orderflow.alerts import Rules, WallAlerts, wording
from app.orderflow.flow import MINUTE
from app.orderflow.walls import Kind, Tally, WallEvent
from tests.test_orderflow_recorder import BEGIN, Venue, _collector, _run

GOLD = MOCK_INSTRUMENT.instrument_id
BASE = f"/api/v1/orderflow/instruments/{GOLD}"


def event(kind=Kind.WITHDRAWN, **more) -> WallEvent:
    values = {
        "number": 1, "kind": kind, "at_ms": BEGIN, "known_ms": BEGIN + 1000, "wall": 1,
        "side": "ASK", "price": 400_100, "qty": 10_000, "before": 50_000,
        "changes": Tally(traded=15_000, withdrawn=25_000), "score": 70, "distance": 30.0,
    }  # fmt: skip
    return WallEvent(**(values | more))


class Phone:
    name = "phone"

    def __init__(self):
        self.got: list[tuple[str, str]] = []

    def send(self, subject: str, body: str) -> None:
        self.got.append((subject, body))


@pytest.fixture
def phone():
    channel = Phone()
    service = AlertService([channel], throttle_seconds=300, workers=1)
    set_alerts(service)
    yield SimpleNamespace(got=channel.got, wait=lambda: service._pool.shutdown(wait=True))
    set_alerts(None)


def test_rules_survive_being_stored(db):
    rules = Rules(True, ("created", "withdrawn", "reduced", "replenished", "migrated"), 100, 500)
    assert len(rules.text()) <= 64  # the column
    preference.save_alerts(db, rules.text())
    assert Rules.read(preference.load_alerts(db)) == rules
    for broken in ("", "x", "1:a:b:created", "1:2"):
        assert Rules.read(broken) == Rules() and not Rules.read(broken).on


@pytest.mark.parametrize(
    ("rules", "seen", "match"),
    [
        (Rules(True), event(), True),
        (Rules(False), event(), False),
        (Rules(True, ("created",)), event(), False),
        (Rules(True, min_score=71), event(), False),
        (Rules(True, max_ticks=29), event(), False),
        (Rules(True), event(Kind.CREATED), True),
        (Rules(True), event(Kind.CREATED, since_known=False), False),
        (Rules(True), event(Kind.EXPIRED), False),
    ],
)
def test_which_events_alert(rules, seen, match):
    assert rules.match(seen) is match


def test_an_alert_says_what_was_measured_and_no_more(phone):
    alerts = WallAlerts()
    alerts.rules = Rules(True, ("created", "withdrawn", "reduced", "replenished", "migrated"))
    alerts.take(MOCK_INSTRUMENT, event())
    alerts.take(MOCK_INSTRUMENT, event(price=400_200))  # the same kind within five minutes
    alerts.take(MOCK_INSTRUMENT, event(Kind.MIGRATED, from_price=400_050))
    phone.wait()
    assert [r.delivery for r in alerts.raised] == ["sent", "held_back", "sent"]
    subject, body = phone.got[0]
    assert subject == "SIMULATED XAUUSDT-MOCK: sell wall withdrawn, 4001.00"
    assert "It fell from 50.000 XAU: 15.000 XAU traded, 25.000 XAU left without a trade" in body
    for kind in (Kind.CREATED, Kind.REDUCED, Kind.REPLENISHED, Kind.WITHDRAWN):
        text = " ".join(wording(MOCK_INSTRUMENT, event(kind))).lower()
        assert "does not show who placed an order" in text
        for claim in ("institution", "spoof", "iceberg", "will ", "manipulat", "smart money"):
            assert claim not in text
    lost = event(Kind.REDUCED, changes=Tally(unexplained=40_000))
    assert "not explained because data is missing" in wording(MOCK_INSTRUMENT, lost)[1]


def test_without_a_channel_the_alert_is_only_listed():
    set_alerts(AlertService([]))
    try:
        alerts = WallAlerts()
        alerts.rules = Rules(True)
        alerts.take(MOCK_INSTRUMENT, event())
        assert [r.delivery for r in alerts.raised] == ["no_channel"]
    finally:
        set_alerts(None)


def test_only_the_owner_sets_alerts(client, db, auth_headers, monkeypatch):
    member = User(email="m@example.com", password_hash="x", role="member")
    db.add(member)
    db.commit()
    member_headers = {"Authorization": f"Bearer {create_access_token(member.id)}"}
    service = orderflow_service.OrderFlowService()
    monkeypatch.setattr(orderflow_service, "_service", service)
    body = {"on": True, "kinds": ["migrated", "created"], "min_score": 40, "max_ticks": 200}
    url = "/api/v1/orderflow/alerts"
    assert client.get(url).status_code == 401
    assert client.put(url, json=body, headers=member_headers).status_code == 403
    saved = client.put(url, json=body, headers=auth_headers).json()
    assert {k: saved[k] for k in body} == body and saved["raised"] == []
    assert client.get(url, headers=member_headers).json()["on"] is True
    assert service.alerts.rules == Rules(True, ("migrated", "created"), 40, 200)
    for wrong in ({"min_score": 101}, {"max_ticks": 0}, {"kinds": ["spoof"]}, {"extra": 1}):
        assert client.put(url, json=body | wrong, headers=auth_headers).status_code == 422


async def test_the_routes(client, auth_headers, monkeypatch):
    venue = Venue()
    collector = _collector(venue)
    service = orderflow_service.OrderFlowService()
    service.collector = collector
    service.alerts = WallAlerts(send=lambda alert: True)
    service.alerts.rules = Rules(True, ("created", "withdrawn", "reduced"), 0)
    collector.walls.on_event = service._wall_event
    monkeypatch.setattr(orderflow_service, "_service", service)

    def read(what: str, status: int = 200) -> dict:
        answer = client.get(f"{BASE}/{what}", headers=auth_headers)
        assert answer.status_code == status, answer.text
        return answer.json()

    read("walls", 404)
    await _run(collector, lambda: venue.now > BEGIN + 12 * MINUTE)
    collector.flow._down = False  # the test run ended; the feed did not

    found = read("walls")
    assert found["mode"] == "LIVE" and found["reach"] == "5.00" and found["percent"] == 99
    assert set(found["around"]) == {"BID", "ASK"} and found["around"]["BID"]["threshold"]
    active = [w for w in found["walls"] if w["ended"] is None]
    ended = [w for w in found["walls"] if w["ended"]]
    assert ended and found["walls"] == active + ended
    for wall in found["walls"]:
        assert wall["score"] == wall["score_size"] + wall["score_time"] + wall["score_distance"]
        assert wall["seconds"] >= 5 and (wall["distance"] is None) is (wall["ended"] is not None)
    assert read("walls?state=ended")["walls"] == ended
    assert all(w["score"] >= 50 for w in read("walls?min_score=50")["walls"])
    numbers = [e["number"] for e in found["events"]]
    assert numbers == sorted(numbers, reverse=True) and len(numbers) > 10
    assert service.alerts.raised and service.alerts.raised[-1].delivery == "sent"

    seen = read("structure?swing=2&min_gap=1")
    assert seen["bars"][-1]["forming"] and not seen["bars"][-2]["forming"]
    closed = max(b["time"] for b in seen["bars"] if not b["forming"])
    assert seen["swings"] and all(s["known"] > s["at"] for s in seen["swings"])
    for name in ("swings", "gaps", "breaks", "divergences", "absorptions"):
        assert all(x["known"][:16] <= seen["bars"][-1]["time"][:16] for x in seen[name]), closed
    for wrong in ("structure?swing=0", "structure?min_gap=0", "structure?interval=2m"):
        read(wrong, 422)
    read("walls?min_score=101", 422)
