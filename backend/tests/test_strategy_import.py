"""Strategy import plug point (D106, docs/26): the two plain importers, the shared source checks,
the API, and the analyser slot. The two analysers (D109) are in test_strategy_analysers.py.
Nothing is ever saved."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationError
from app.core.security import create_access_token
from app.db.models import User
from app.strategies.templates import list_templates
from app.strategy_import import registry, service
from app.strategy_import.contract import MAX_SOURCE_BYTES, AnalysisContext, ImportSource
from app.strategy_import.signal_list import MAX_ROWS
from tests.strategy_import_kit import ExampleAnalyser, assert_conforms, table_counts

API = "/api/v1/strategy-import"
SIGNALS_CSV = (
    "timestamp,action,price,comment\n"
    "2026-11-26T09:32:00+05:30,ENTER_LONG,24510.5,breakout\n"
    "2026-11-26T11:05:00+05:30,EXIT,24580,\n"
    "2026-11-27 10:15:00,enter_short,24400,\n"
    "2026-11-27T15:10:00+05:30,ENTER_LONG,,late\n"
    "2026-11-27T15:20:00+05:30,EXIT,,\n"
)
FX_CSV = (
    "time,signal\n"
    "2026-11-25T09:00:00Z,ENTER_LONG\n"  # London
    "2026-11-25T14:00:00,ENTER_SHORT\n"  # London and New York, read as UTC
    "2026-11-25T16:00:00Z,EXIT\n"
)


def _template(template_id: str = "ema_cross_rsi") -> dict[str, Any]:
    return copy.deepcopy(next(t["dsl_json"] for t in list_templates() if t["id"] == template_id))


def _document(version: str) -> dict[str, Any]:
    """A valid rule document of each supported schema version."""
    doc = _template()
    doc["dsl_schema_version"] = version
    if version in ("1.1", "1.3", "1.4"):
        doc["short_entry"] = copy.deepcopy(doc["exit"])
        doc["short_exit"] = copy.deepcopy(doc["entry"])
    if version == "1.2":
        doc["option"] = {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"}
        doc["risk"]["target"] = {"method": "percent", "value": "40"}
    if version == "1.3":
        doc["context"]["exit_time"] = "15:15"
    if version == "1.4":
        del doc["context"]["session_filter"]
        doc["context"]["market_sessions"] = ["london", "new_york"]
    return doc


VERSIONS = ("1.0", "1.1", "1.2", "1.3", "1.4")
SAMPLES = {
    "rules_json": [
        ImportSource(kind="json", content=json.dumps(_document(v)), market=m)
        for v in VERSIONS
        for m in ("india", "forex")
    ],
    "signal_list": [
        ImportSource(kind="csv", content=SIGNALS_CSV),
        ImportSource(kind="csv", content=FX_CSV, market="forex"),
    ],
}


def _rules(content: str, market: str = "india") -> dict[str, Any]:
    return service.run_import("rules_json", ImportSource("json", content, market=market))


def _signals(content: str, market: str = "india") -> dict[str, Any]:
    return service.run_import("signal_list", ImportSource("csv", content, market=market))


def _paths(result: dict[str, Any]) -> list[str]:
    return [e["path"] for e in result["errors"]]


# --- Registry and conformance ---------------------------------------------------------------


def test_every_registered_importer_has_samples_and_passes_the_kit(db: Session):
    ids = [d.id for d in registry.descriptors()]
    assert ids == ["bot_text", "rules_json", "signal_list", "trade_history"]
    for importer_id in [i for i in ids if not registry.is_analyser(i)]:
        assert importer_id in SAMPLES, f"add samples for {importer_id} to SAMPLES"
        assert_conforms(registry.get(importer_id), SAMPLES[importer_id], db=db)


def test_only_the_bot_text_analyser_uses_ai_and_bot_config_is_still_reserved():
    assert [d.id for d in registry.descriptors() if d.uses_ai] == ["bot_text"]
    assert sorted(registry._ANALYSERS) == ["bot_text", "trade_history"]
    assert set(registry._ANALYSERS) < set(registry.RESERVED_ANALYSER_IDS)
    with pytest.raises(NotFoundError):
        registry.get("bot_config")


def test_reserved_and_duplicate_ids_are_refused():
    from app.strategy_import.contract import ImporterDescriptor

    class Squatter:
        descriptor = ImporterDescriptor(id="bot_config", name="x", kinds=("json",), help="x")

    with pytest.raises(ValueError, match="reserved"):
        registry.register(Squatter())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="already registered"):
        registry.register(registry.get("rules_json"))  # type: ignore[arg-type]


def test_the_kit_rejects_an_importer_that_reports_an_invalid_draft_as_valid():
    from app.strategy_import.contract import ImporterDescriptor, ImportResult

    class Careless:
        descriptor = ImporterDescriptor(id="careless", name="Careless", kinds=("text",), help="x")

        def run(self, source: ImportSource) -> ImportResult:
            return ImportResult(
                draft={"nonsense": True}, valid=True, notes=["ok"], confidence="high"
            )

    with pytest.raises(AssertionError):
        assert_conforms(Careless(), [ImportSource(kind="text", content="anything")])


# --- rules_json -----------------------------------------------------------------------------


@pytest.mark.parametrize("version", VERSIONS)
def test_rules_json_accepts_every_schema_version(version: str):
    doc = _document(version)
    result = _rules(json.dumps(doc))
    assert result["valid"] is True, result["errors"]
    assert result["dsl_json"] == doc
    assert result["confidence"] == "exact"
    assert result["errors"] == [] and result["saved"] is False
    assert f"schema version {version}" in result["notes"][0]


@pytest.mark.parametrize("template", [t["id"] for t in list_templates()])
def test_rules_json_round_trips_every_built_in_template(template: str):
    assert _rules(json.dumps(_template(template)))["valid"] is True


@pytest.mark.parametrize("version", VERSIONS)
def test_rules_json_reports_problems_with_paths(version: str):
    doc = _document(version)
    doc["risk"]["stop_loss"]["value"] = "-1"
    doc["entry"]["conditions"][0]["left"] = "no_such_indicator"
    doc["surprise"] = 1
    result = _rules(json.dumps(doc))
    assert result["valid"] is False
    assert result["dsl_json"] == doc  # loaded as it is, so it can be corrected
    assert {"risk.stop_loss.value", "surprise"} <= set(_paths(result))
    doc.pop("surprise")
    doc["risk"]["stop_loss"]["value"] = "1"
    assert "entry.conditions[0].left" in _paths(_rules(json.dumps(doc)))


@pytest.mark.parametrize(
    ("version", "change"),
    [
        ("1.0", lambda d: d.update(short_entry=d["exit"], short_exit=d["entry"])),
        (
            "1.1",
            lambda d: d.update(
                option={"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"}
            ),
        ),
        ("1.2", lambda d: d["context"].update(exit_time="15:15")),
        ("1.3", lambda d: d["context"].update(market_sessions=["london"])),
        ("1.4", lambda d: d["context"].update(market_sessions=["london", "london"])),
    ],
)
def test_rules_json_refuses_a_feature_the_schema_version_does_not_have(version, change):
    doc = _document(version)
    change(doc)
    result = _rules(json.dumps(doc))
    assert result["valid"] is False and result["errors"]


def test_rules_json_unwraps_an_exported_version_and_lists_what_it_left_out():
    exported = {"id": "abc", "strategy_id": "s1", "version_int": 3, "dsl_json": _document("1.3")}
    result = _rules(json.dumps(exported))
    assert result["valid"] is True
    assert result["dsl_json"] == exported["dsl_json"]
    assert any("id, strategy_id, version_int" in line for line in result["unmapped"])


def test_rules_json_keeps_decimals_exact_and_says_so():
    text = json.dumps(_document("1.0")).replace('"value": "1.5"', '"value": 1.10')
    result = _rules(text)
    assert result["valid"] is True
    assert result["dsl_json"]["risk"]["stop_loss"]["value"] == "1.10"  # text, never a float
    assert any("bare decimal" in note for note in result["notes"])


def test_rules_json_reports_repeated_keys_instead_of_keeping_the_last():
    text = json.dumps(_document("1.0"))[:-1] + ', "meta": {"name": "second"}}'
    result = _rules(text)
    assert result["valid"] is False
    assert any('"meta" appears more than once' in e["message"] for e in result["errors"])


@pytest.mark.parametrize(
    "text", ["not json", "[1, 2]", '{"a": NaN}', "[" * 100_000, '{"dsl_json": "x"}', "12"]
)
def test_rules_json_gives_no_draft_for_text_that_is_not_a_document(text: str):
    result = _rules(text)
    assert result["dsl_json"] is None and result["valid"] is False
    assert _paths(result) == ["source"] and result["confidence"] == "none"
    assert result["notes"]


def test_rules_json_notes_a_forex_document_sent_for_the_indian_market():
    result = _rules(json.dumps(_document("1.4")), market="india")
    assert result["valid"] is True
    assert any("refused on an Indian instrument" in note for note in result["notes"])
    forex = _rules(json.dumps(_document("1.3")), market="forex")
    assert any("IST clock times" in note for note in forex["notes"])


# --- signal_list ----------------------------------------------------------------------------


def test_signal_list_returns_the_outside_signals_template_and_invents_no_rule():
    result = _signals(SIGNALS_CSV)
    template = _template("manual_signals")
    draft = result["dsl_json"]
    assert result["valid"] is True and result["confidence"] == "low"
    for key in ("dsl_schema_version", "context", "indicators", "entry", "exit", "risk"):
        assert draft[key] == template[key]
    assert "short_entry" not in draft
    assert any("cannot be worked out" in note for note in result["notes"])
    assert any("were not imported" in line for line in result["unmapped"])


def test_signal_list_summarises_the_file():
    result = _signals(SIGNALS_CSV)
    summary = result["summary"]
    assert summary["rows"] == 5 and summary["signals"] == 5 and summary["skipped_rows"] == 0
    assert summary["by_action"] == {"ENTER_LONG": 2, "ENTER_SHORT": 1, "EXIT": 2}
    assert summary["first_ts"] == "2026-11-26T04:02:00+00:00"  # stored as UTC
    assert summary["last_ts"] == "2026-11-27T09:50:00+00:00"
    assert summary["days"] == 2 and summary["sides"] == ["long", "short"]
    assert summary["with_price"] == 3
    assert summary["sessions"] == {
        "timezone": "IST",
        "earliest_entry": "09:32",
        "latest_entry": "15:10",
        "entries_outside_nse_hours": 0,
        "entries_outside_draft_session": 1,
        "entries_without_time": 0,
    }
    unmapped = " ".join(result["unmapped"])
    assert "1 entry signal(s) fall outside" in unmapped
    assert "3 price(s) were not used" in unmapped
    assert "Columns not used: comment" in unmapped
    assert any("1 timestamp(s) had no offset and were read as IST" in n for n in result["notes"])


def test_signal_list_for_forex_uses_market_sessions_and_utc():
    result = _signals(FX_CSV, market="forex")
    draft = result["dsl_json"]
    assert result["valid"] is True, result["errors"]
    assert draft["dsl_schema_version"] == "1.4"
    assert draft["context"] == {"timeframe": "5m", "market_sessions": ["london", "new_york"]}
    sessions = result["summary"]["sessions"]
    assert sessions["by_centre"] == {"sydney": 0, "tokyo": 0, "london": 2, "new_york": 1}
    assert sessions["entries_while_market_closed"] == 0
    assert any("read as UTC" in note for note in result["notes"])
    assert any("not a trading rule" in note for note in result["notes"])


def test_signal_list_for_forex_sets_no_session_filter_it_cannot_justify():
    text = (
        "timestamp,action\n"
        "2026-11-28T12:00:00Z,ENTER_LONG\n"  # Saturday: market closed
    )
    result = _signals(text, market="forex")
    assert result["valid"] is True
    assert "market_sessions" not in result["dsl_json"]["context"]
    assert result["summary"]["sessions"]["entries_while_market_closed"] == 1
    assert any("market is closed" in line for line in result["unmapped"])


def test_signal_list_lists_rows_it_could_not_read_and_does_not_guess_buy_or_sell():
    text = (
        "Timestamp , Action\n"
        "2026-11-27T09:30:00+05:30,BUY\n"
        "yesterday,ENTER_LONG\n"
        "2026-11-27T09:45:00+05:30\n"
        "\n"
        "2026-11-27T10:00:00+05:30,EXIT\n"
    )
    result = _signals(text)
    assert result["summary"]["signals"] == 1 and result["summary"]["skipped_rows"] == 3
    unmapped = result["unmapped"]
    assert "row 2: action 'BUY' is not known" in unmapped
    assert "row 3: timestamp 'yesterday' is not readable" in unmapped
    assert "row 4: too few columns" in unmapped


def test_signal_list_caps_the_listed_bad_rows():
    text = "timestamp,action\n" + "x,ENTER_LONG\n" * 30 + "2026-11-27T10:00:00+05:30,EXIT\n"
    unmapped = _signals(text)["unmapped"]
    assert "and 10 more row(s) that were not readable" in unmapped


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("2026-11-27T09:30:00+05:30,ENTER_LONG\n", "must be a header"),
        ("when,what\n2026-11-27T09:30:00+05:30,ENTER_LONG\n", "must be a header"),
        ("timestamp,action\n", "no row holds a readable signal"),
        ("timestamp,action\nx,y\nz,ENTER_LONG\n", "no row holds a readable signal"),
        ("timestamp,action\n" + "2026-11-27T09:30:00Z,EXIT\n" * (MAX_ROWS + 1), "the limit is"),
        ('timestamp,action\n"' + "a" * 140_000 + '",EXIT\n', "not a readable CSV"),
    ],
)
def test_signal_list_gives_no_draft_for_a_malformed_csv(text: str, message: str):
    result = _signals(text)
    assert result["dsl_json"] is None and result["valid"] is False
    assert message in result["errors"][0]["message"]
    assert result["notes"]


# --- Shared source checks -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        (ImportSource("json", "a" * (MAX_SOURCE_BYTES + 1)), "too_large"),
        (ImportSource("json", "é" * (MAX_SOURCE_BYTES // 2 + 1)), "too_large"),  # bytes, not chars
        (ImportSource("json", "\x89PNG\r\n\x1a\n\x00\x00"), "binary"),
        (ImportSource("json", "MZ�� binary read as text"), "binary"),
        (ImportSource("json", "   "), "empty"),
        (ImportSource("csv", "{}"), "kind"),
        (ImportSource("json", "{}", market="crypto"), "market"),
    ],
)
def test_bad_sources_are_refused_before_an_importer_runs(source: ImportSource, reason: str):
    with pytest.raises(ValidationError) as caught:
        service.run_import("rules_json", source)
    assert caught.value.details is not None and caught.value.details["reason"] == reason


def test_a_byte_order_mark_is_accepted_and_the_content_never_shows_in_a_repr():
    result = _rules("﻿" + json.dumps(_document("1.0")))
    assert result["valid"] is True
    assert "SECRET" not in repr(ImportSource("json", "SECRET"))


# --- API ------------------------------------------------------------------------------------


def _run(client: TestClient, headers, importer_id: str, **body: Any):
    return client.post(f"{API}/importers/{importer_id}/run", json=body, headers=headers)


def test_routes_need_a_login(client: TestClient):
    assert client.get(f"{API}/importers").status_code == 401
    assert _run(client, {}, "rules_json", kind="json", content="{}").status_code == 401


def test_list_importers(client: TestClient, auth_headers):
    body = client.get(f"{API}/importers", headers=auth_headers).json()
    assert [i["id"] for i in body["items"]] == [
        "bot_text",
        "rules_json",
        "signal_list",
        "trade_history",
    ]
    assert body["items"][1]["kinds"] == ["json"] and body["items"][1]["uses_ai"] is False
    assert body["items"][1]["options"] == []
    assert set(body["items"][0]) == {
        "id",
        "name",
        "kinds",
        "markets",
        "help",
        "uses_ai",
        "max_bytes",
        "example",
        "options",
    }
    assert body["limits"] == {"max_bytes": MAX_SOURCE_BYTES}
    assert body["markets"] == ["india", "forex"]
    assert body["reserved_ids"] == ["trade_history", "bot_text", "bot_config"]


def test_run_returns_a_draft_and_saves_nothing(client: TestClient, auth_headers, db: Session):
    before = table_counts(db)
    r = _run(
        client,
        auth_headers,
        "rules_json",
        kind="json",
        content=json.dumps(_document("1.3")),
        filename="export.json",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["importer_id"] == "rules_json" and body["filename"] == "export.json"
    assert body["valid"] is True and body["saved"] is False
    assert set(body) == {
        "importer_id",
        "filename",
        "valid",
        "dsl_json",
        "errors",
        "notes",
        "unmapped",
        "confidence",
        "summary",
        "saved",
    }
    r = _run(client, auth_headers, "signal_list", kind="csv", content=FX_CSV, market="forex")
    assert r.status_code == 200 and r.json()["dsl_json"]["dsl_schema_version"] == "1.4"
    assert table_counts(db) == before
    assert client.get("/api/v1/strategies", headers=auth_headers).json() in ([], {"items": []})


def test_the_draft_saves_through_the_existing_strategy_routes(client: TestClient, auth_headers):
    draft = _run(client, auth_headers, "signal_list", kind="csv", content=SIGNALS_CSV).json()
    strategy = client.post("/api/v1/strategies", json={"name": "Imported"}, headers=auth_headers)
    saved = client.post(
        f"/api/v1/strategies/{strategy.json()['id']}/versions",
        json={"dsl_json": draft["dsl_json"]},
        headers=auth_headers,
    )
    assert saved.status_code == 200, saved.text


def test_a_member_can_import_and_content_problems_are_not_http_errors(
    client: TestClient, db: Session
):
    member = User(email="member@local", password_hash="x", role="member")
    db.add(member)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(member.id)}"}
    r = _run(client, headers, "rules_json", kind="json", content="{broken")
    assert r.status_code == 200
    assert r.json()["dsl_json"] is None and r.json()["errors"][0]["path"] == "source"


def test_unknown_importer_is_a_404_in_the_usual_error_shape(client: TestClient, auth_headers):
    r = _run(client, auth_headers, "telepathy", kind="json", content="{}")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"
    assert r.json()["error"]["details"] == {"importer_id": "telepathy"}
    assert _run(client, auth_headers, "bot_config", kind="json", content="{}").status_code == 404


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"kind": "json", "content": "x" * (MAX_SOURCE_BYTES + 1)}, "too_large"),
        ({"kind": "json", "content": "GIF89a\u0000\u0001"}, "binary"),
        ({"kind": "json", "content": ""}, "empty"),
        ({"kind": "text", "content": "{}"}, "kind"),
        ({"kind": "json", "content": "{}", "market": "moon"}, "market"),
    ],
)
def test_refused_sources_are_422_with_a_reason(client: TestClient, auth_headers, body, reason):
    r = _run(client, auth_headers, "rules_json", **body)
    assert r.status_code == 422
    error = r.json()["error"]
    assert error["code"] == "VALIDATION_ERROR" and error["details"]["reason"] == reason
    if reason == "too_large":
        assert error["details"]["limit_bytes"] == MAX_SOURCE_BYTES


# --- The analyser slot, shown with the smallest analyser that fits it -------------------------


@pytest.fixture
def analyser(monkeypatch) -> ExampleAnalyser:
    registry.descriptors()  # make sure the built-ins are loaded before adding one
    example = ExampleAnalyser()
    monkeypatch.setitem(registry._ANALYSERS, example.descriptor.id, example)
    return example


def test_an_analyser_plugs_in_with_no_api_change(
    client: TestClient, auth_headers, user: User, db: Session, analyser: ExampleAnalyser
):
    listed = client.get(f"{API}/importers", headers=auth_headers).json()["items"]
    assert "example_analyser" in [i["id"] for i in listed]
    before = table_counts(db)
    r = _run(client, auth_headers, "example_analyser", kind="csv", content="a,b\n1,2\n")
    assert r.status_code == 200, r.text
    assert r.json()["confidence"] == "low" and r.json()["saved"] is False
    assert analyser.seen_user_ids == [user.id]  # it was given the signed-in user
    assert table_counts(db) == before
    too_big = _run(
        client, auth_headers, "example_analyser", kind="csv", content="a" * (MAX_SOURCE_BYTES + 1)
    )
    assert too_big.status_code == 422  # the same limits apply


def test_the_example_analyser_passes_the_same_kit(db: Session, user: User):
    assert_conforms(
        ExampleAnalyser(),
        [ImportSource(kind="csv", content="a,b\n1,2\n")],
        db=db,
        context=AnalysisContext(db=db, user=user),
    )
