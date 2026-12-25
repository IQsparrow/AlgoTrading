"""AI framework (D94): provider contract, encrypted connections, budget and call log, the
strategy-draft repair loop, and the backtest explainer's number check. No network anywhere."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from sqlalchemy import select

from app.ai import anthropic_provider, registry, service
from app.ai.contract import (
    AIMessage,
    AIProviderDescriptor,
    AIProviderError,
    AIRequest,
    AIResponse,
    Credentials,
    ModelInfo,
)
from app.ai.explain import build_facts, unverified_numbers
from app.ai.strategy_draft import MAX_ATTEMPTS, dsl_reference, extract, system_prompt
from app.brokers.contract import FieldSpec, missing_required
from app.core.security import create_access_token
from app.db.models import AICall, AIConnection, BacktestRun, User
from app.indicators.registry import DEFAULTS
from app.strategies.dsl import INDICATOR_OUTPUTS
from app.strategies.templates import list_templates
from app.strategies.validator import validate_dsl

FAKE = AIProviderDescriptor(
    id="fake",
    name="Fake AI",
    fields=(FieldSpec("api_key", "API key", secret=True),),
    models=(ModelInfo("fake-high", "High", "high"), ModelInfo("fake-fast", "Fast", "fast")),
    default_model="fake-high",
)
VALID_DSL = list_templates()[0]["dsl_json"]


class FakeProvider:
    """Answers from a script. Each step is a text, an AIResponse, or an exception to raise."""

    descriptor = FAKE

    def __init__(self, script: list[object]) -> None:
        self.script = list(script)
        self.requests: list[AIRequest] = []
        self.keys: list[str] = []

    def validate(self, credentials: Credentials) -> list[str]:
        return missing_required(FAKE, credentials)

    def complete(self, credentials: Credentials, request: AIRequest) -> AIResponse:
        self.requests.append(request)
        self.keys.append(credentials.get("api_key"))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, AIResponse):
            return step
        return AIResponse(text=str(step), model=request.model, input_tokens=100, output_tokens=50)


def _answer(document: object, notes: str = "Assumed EMA 9/21.") -> str:
    body = document if isinstance(document, str) else json.dumps(document)
    return f"<strategy_json>\n{body}\n</strategy_json>\n<notes>\n{notes}\n</notes>"


@pytest.fixture
def fake(monkeypatch):
    registry.descriptors()

    def install(script: list[object]) -> FakeProvider:
        provider = FakeProvider(script)
        monkeypatch.setitem(registry._REGISTRY, "fake", provider)
        return provider

    return install


def _connect(client, headers, **config):
    body = {
        "provider_id": "fake",
        "label": "My AI",
        "secrets": {"api_key": "SK-TEST-SECRET"},
        "config": config,
    }
    response = client.post("/api/v1/ai/connections", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------- connections and budget


def test_providers_list_anthropic_with_current_models(client, auth_headers):
    body = client.get("/api/v1/ai/providers", headers=auth_headers).json()
    entry = next(i for i in body["items"] if i["id"] == "anthropic")
    assert entry["default_model"] == "claude-opus-5-5"
    assert {m["id"] for m in entry["models"]} == {
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
    }
    assert body["use_cases"] == [
        "strategy_draft",
        "explain_backtest",
        "telegram_parse",
        "orderflow_analysis",
    ]
    assert client.get("/api/v1/ai/providers").status_code == 401


def test_the_key_is_encrypted_and_never_returned(client, auth_headers, db, fake):
    fake([])
    created = _connect(client, auth_headers)
    assert created["secrets_set"] == ["api_key"] and created["is_default"] is True
    listed = client.get("/api/v1/ai/connections", headers=auth_headers)
    assert "SK-TEST-SECRET" not in listed.text
    row = db.scalar(select(AIConnection))
    assert "SK-TEST-SECRET" not in row.secrets_encrypted
    assert service.credentials_of(row).get("api_key") == "SK-TEST-SECRET"


def test_connection_validation(client, auth_headers, fake):
    fake([])
    base = {"provider_id": "fake", "label": "x", "secrets": {"api_key": "K"}, "config": {}}

    def post(**changes):
        return client.post("/api/v1/ai/connections", json={**base, **changes}, headers=auth_headers)

    assert post(secrets={}).status_code == 422
    assert post(secrets={"api_key": "K", "other": "x"}).status_code == 422
    assert post(config={"model_strategy_draft": "nope"}).status_code == 422
    assert post(config={"monthly_token_budget": -1}).status_code == 422
    assert post(config={"surprise": 1}).status_code == 422
    assert post(provider_id="missing").status_code == 404
    assert post().status_code == 201
    assert post().status_code == 422  # duplicate label


def test_another_user_cannot_use_or_see_a_connection(client, auth_headers, db, fake):
    provider = fake([_answer(VALID_DSL)])
    connection_id = _connect(client, auth_headers)["id"]
    other = User(email="other@local", password_hash="x")
    db.add(other)
    db.commit()
    other_headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    assert client.get("/api/v1/ai/connections", headers=other_headers).json()["items"] == []
    path = f"/api/v1/ai/connections/{connection_id}"
    assert client.patch(path, json={"label": "y"}, headers=other_headers).status_code == 404
    assert client.delete(path, headers=other_headers).status_code == 404
    draft = client.post("/api/v1/ai/strategy-draft", json={"idea": "x"}, headers=other_headers)
    assert draft.status_code == 409 and draft.json()["error"]["code"] == "AI_NOT_CONFIGURED"
    assert provider.requests == []


def test_calls_are_logged_and_the_budget_stops_further_calls(client, auth_headers, db, fake):
    provider = fake([_answer(VALID_DSL), _answer(VALID_DSL)])
    _connect(client, auth_headers, monthly_token_budget=120)
    first = client.post(
        "/api/v1/ai/strategy-draft", json={"idea": "ema cross"}, headers=auth_headers
    )
    assert first.status_code == 200 and first.json()["valid"] is True
    call = db.scalar(select(AICall))
    assert (call.use_case, call.model, call.outcome) == ("strategy_draft", "fake-high", "ok")
    assert (call.input_tokens, call.output_tokens) == (100, 50)
    usage = client.get("/api/v1/ai/usage", headers=auth_headers).json()
    assert usage["used_tokens"] == 150 and usage["remaining_tokens"] == 0 and usage["calls"] == 1

    second = client.post("/api/v1/ai/strategy-draft", json={"idea": "again"}, headers=auth_headers)
    assert second.status_code == 409 and second.json()["error"]["code"] == "AI_BUDGET_EXCEEDED"
    assert len(provider.requests) == 1  # the provider was not asked again


def test_last_months_calls_do_not_count(db, user, fake):
    fake([])
    db.add(AIConnection(user_id=user.id, provider_id="fake", label="a", config={}))
    db.add(
        AICall(
            user_id=user.id,
            use_case="strategy_draft",
            provider_id="fake",
            model="m",
            input_tokens=900,
            output_tokens=900,
            outcome="ok",
            created_at=datetime(2026, 10, 31, 23, 59, tzinfo=UTC),
        )
    )
    db.commit()
    state = service.usage(db, user, now=datetime(2026, 11, 1, 0, 0, tzinfo=UTC))
    assert state["used_tokens"] == 0 and state["calls"] == 0


def test_a_provider_failure_is_logged_and_reported(client, auth_headers, db, fake):
    fake([AIProviderError("Could not reach the AI provider.", retryable=True)])
    _connect(client, auth_headers)
    response = client.post("/api/v1/ai/strategy-draft", json={"idea": "x"}, headers=auth_headers)
    assert response.status_code == 502
    assert response.json()["error"]["details"] == {"retryable": True}
    assert db.scalar(select(AICall)).outcome == "error"


def test_the_model_per_use_case_comes_from_the_connection(client, auth_headers, fake):
    provider = fake([_answer(VALID_DSL)])
    _connect(client, auth_headers, model_strategy_draft="fake-fast")
    client.post("/api/v1/ai/strategy-draft", json={"idea": "x"}, headers=auth_headers)
    assert provider.requests[0].model == "fake-fast"
    assert provider.keys == ["SK-TEST-SECRET"]


# ---------------------------------------------------------------- strategy draft


def test_a_valid_draft_is_returned_but_never_saved(client, auth_headers, db, fake):
    provider = fake([_answer(VALID_DSL, "Uses EMA 9 and 21.")])
    _connect(client, auth_headers)
    body = client.post(
        "/api/v1/ai/strategy-draft",
        json={"idea": "Buy when the fast EMA crosses the slow EMA", "timeframe": "15m"},
        headers=auth_headers,
    ).json()
    assert body["valid"] is True and body["attempts"] == 1 and body["saved"] is False
    assert body["notes"] == "Uses EMA 9 and 21."
    assert validate_dsl(body["dsl_json"]).valid
    assert client.get("/api/v1/strategies", headers=auth_headers).json() in ([], {"items": []})
    request = provider.requests[0]
    assert "Buy when the fast EMA crosses the slow EMA" in request.messages[0].content
    assert "Preferred timeframe: 15m." in request.messages[0].content


def test_validator_errors_are_fed_back_and_the_repair_is_accepted(client, auth_headers, fake):
    broken = copy.deepcopy(VALID_DSL)
    broken["entry"]["conditions"][0]["left"] = "ema_missing"
    broken["risk"]["stop_loss"]["value"] = 1.5  # a bare decimal: kept exact as a string
    provider = fake([_answer(broken), _answer(VALID_DSL)])
    _connect(client, auth_headers)
    body = client.post(
        "/api/v1/ai/strategy-draft", json={"idea": "ema cross"}, headers=auth_headers
    ).json()
    assert body["valid"] is True and body["attempts"] == 2
    assert body["usage"] == {
        "input_tokens": 200,
        "output_tokens": 100,
        "calls": 2,
        "models": ["fake-high"],
    }
    repair = provider.requests[1].messages
    assert [m.role for m in repair] == ["user", "assistant", "user"]
    assert "ema_missing" in repair[2].content and "<errors>" in repair[2].content
    assert "float" not in repair[2].content  # 1.5 was read as "1.5", not rejected as a float


def test_the_loop_stops_after_the_attempt_limit_and_reports_the_errors(client, auth_headers, fake):
    provider = fake(["no tags here", _answer("{not json"), _answer({"meta": {}})])
    _connect(client, auth_headers)
    body = client.post("/api/v1/ai/strategy-draft", json={"idea": "x"}, headers=auth_headers).json()
    assert body["valid"] is False and body["attempts"] == MAX_ATTEMPTS == 3
    assert body["errors"] and body["saved"] is False
    assert len(provider.requests) == 3
    assert "no <strategy_json> block" in provider.requests[1].messages[2].content
    assert "not valid JSON" in provider.requests[2].messages[4].content


def test_a_refusal_ends_the_draft_without_a_document(client, auth_headers, db, fake):
    fake([AIResponse(text="", model="fake-high", input_tokens=10, output_tokens=0, refused=True)])
    _connect(client, auth_headers)
    body = client.post("/api/v1/ai/strategy-draft", json={"idea": "x"}, headers=auth_headers).json()
    assert body == {
        "valid": False,
        "dsl_json": None,
        "errors": [],
        "notes": "",
        "attempts": 1,
        "refused": True,
        "saved": False,
        "usage": {"input_tokens": 10, "output_tokens": 0, "calls": 1, "models": ["fake-high"]},
    }
    assert db.scalar(select(AICall)).outcome == "refused"


def test_draft_input_validation(client, auth_headers, fake):
    fake([])
    _connect(client, auth_headers)

    def post(**body):
        return client.post("/api/v1/ai/strategy-draft", json=body, headers=auth_headers)

    assert post(idea="   ").status_code == 422
    assert post(idea="x" * 4001).status_code == 422
    assert post(idea="x", timeframe="7m").status_code == 422
    assert post(idea="x", segment="CRYPTO").status_code == 422


def test_extract_handles_fences_and_missing_blocks():
    fenced = '<strategy_json>\n```json\n{"a": 1.50}\n```\n</strategy_json><notes>n</notes>'
    assert extract(fenced) == ({"a": "1.50"}, "n", "")
    assert extract("nothing")[2] == "the answer has no <strategy_json> block"


def test_the_prompt_reference_covers_every_indicator_and_every_template_validates():
    reference = dsl_reference()
    for name in INDICATOR_OUTPUTS:
        assert f"- {name}:" in reference
    # Chart-only indicators are not part of the strategy rules, so the AI is not told to use them.
    for name in set(DEFAULTS) - set(INDICATOR_OUTPUTS):
        assert f"- {name}:" not in reference
    prompt = system_prompt()
    for template in list_templates():
        assert validate_dsl(template["dsl_json"]).valid
        assert (template["name"] in prompt) is (template["category"] != "signals")


# ---------------------------------------------------------------- explain backtest


def _run(db, user) -> BacktestRun:
    now = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    run = BacktestRun(
        user_id=user.id,
        strategy_version_id="v-none",
        instrument_id="i-none",
        timeframe="15m",
        from_ts=datetime(2026, 11, 11, tzinfo=UTC),
        to_ts=datetime(2026, 11, 14, tzinfo=UTC),
        cost_model_json={},
        config_json={},
        data_snapshot_json={},
        report_json={
            "config": {"initial_capital": "100000.00"},
            "costs_itemized": {"total": "10.34"},
            "metrics": {"net_pnl": "9.96", "gross_pnl": "20.30", "max_drawdown_pct": "1.234567"},
            "trades": [
                {"seq": 1, "net_pnl": "25.50", "exit_reason": "target"},
                {"seq": 2, "net_pnl": "-15.54", "exit_reason": "stop"},
            ],
            "skipped": [],
        },
        result_sha256="0" * 64,
        finished_at=now,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def test_facts_carry_counts_so_the_model_need_not_compute_them(db, user):
    facts = build_facts(db, _run(db, user))
    assert facts["trade_stats"] == {
        "trade_count": 2,
        "winning_trades": 1,
        "losing_trades": 1,
        "flat_trades": 0,
        "exits_by_reason": {"target": 1, "stop": 1},
    }
    assert facts["trades_omitted"] == 0


def test_numbers_not_in_the_facts_are_flagged(db, user):
    facts = build_facts(db, _run(db, user))
    answer = (
        "On 2026-11-12 at 09:15 the test made 2 trades for a net profit of 9.96 after costs of "
        "10.34. The drawdown was about 1.23. The win rate was 73.5 and profit could reach 5,000."
    )
    assert unverified_numbers(answer, facts) == ["73.5", "5,000"]


def test_explain_returns_text_and_flags(client, auth_headers, db, user, fake):
    provider = fake(["Net profit was 9.96 on 2 trades. Expect 42.5 next month."])
    _connect(client, auth_headers)
    run = _run(db, user)
    body = client.post(
        "/api/v1/ai/explain-backtest",
        json={"run_id": run.id, "question": "Why so small?"},
        headers=auth_headers,
    ).json()
    assert body["text"].startswith("Net profit was 9.96")
    assert body["unverified_numbers"] == ["42.5"]
    assert body["refused"] is False
    sent = provider.requests[0].messages[0].content
    assert "<backtest_facts>" in sent and "Why so small?" in sent and '"net_pnl": "9.96"' in sent
    assert db.scalar(select(AICall)).use_case == "explain_backtest"


def test_explain_is_scoped_to_the_runs_owner(client, db, user, fake):
    fake(["never used"])
    run = _run(db, user)
    other = User(email="other@local", password_hash="x")
    db.add(other)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    response = client.post("/api/v1/ai/explain-backtest", json={"run_id": run.id}, headers=headers)
    assert response.status_code == 404


# ---------------------------------------------------------------- Anthropic provider (stubbed)


class _StubMessages:
    def __init__(self, outcome: object) -> None:
        self.outcome = outcome
        self.kwargs: dict = {}

    def create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _stub(monkeypatch, outcome: object) -> _StubMessages:
    messages = _StubMessages(outcome)
    seen: dict = {}

    def make(api_key: str):
        seen["api_key"] = api_key
        return SimpleNamespace(beta=SimpleNamespace(messages=messages))

    monkeypatch.setattr(anthropic_provider, "_client", make)
    messages.seen = seen  # type: ignore[attr-defined]
    return messages


def _message(stop_reason: str = "end_turn"):
    return SimpleNamespace(
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text="Hello "),
            SimpleNamespace(type="text", text="there"),
        ],
        model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=11, output_tokens=7),
        stop_reason=stop_reason,
    )


REQUEST = AIRequest(
    system="sys",
    messages=(),
    model="claude-opus-5-5",
    max_tokens=1000,
    effort="high",
)
KEY = Credentials(secrets={"api_key": " sk-ant-test "})


def test_anthropic_request_shape_and_response_mapping(monkeypatch):
    stub = _stub(monkeypatch, _message())
    response = registry.get("anthropic").complete(KEY, REQUEST)
    assert stub.seen["api_key"] == "sk-ant-test"
    assert stub.kwargs["model"] == "claude-opus-5-5"
    assert stub.kwargs["output_config"] == {"effort": "high"}
    assert stub.kwargs["fallbacks"] == "default"
    assert stub.kwargs["betas"] == ["server-side-fallback-2026-07-01"]
    assert "thinking" not in stub.kwargs and "temperature" not in stub.kwargs
    assert (response.text, response.input_tokens, response.output_tokens) == ("Hello there", 11, 7)
    assert response.refused is False and response.truncated is False


def test_anthropic_haiku_sends_no_fallback_parameter(monkeypatch):
    stub = _stub(monkeypatch, _message())
    haiku = AIRequest(system="s", messages=(), model="claude-haiku-5-5")
    registry.get("anthropic").complete(KEY, haiku)
    assert "fallbacks" not in stub.kwargs and "betas" not in stub.kwargs


def test_anthropic_refusal_and_truncation_are_flags_not_errors(monkeypatch):
    _stub(monkeypatch, _message("refusal"))
    assert registry.get("anthropic").complete(KEY, REQUEST).refused is True
    _stub(monkeypatch, _message("max_tokens"))
    assert registry.get("anthropic").complete(KEY, REQUEST).truncated is True


def _status_error(cls, status: int):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom sk-ant-test", response=httpx2.Response(status, request=request), body=None)


@pytest.mark.parametrize(
    ("error", "retryable", "fragment"),
    [
        (lambda: _status_error(anthropic.AuthenticationError, 401), False, "rejected the API key"),
        (lambda: _status_error(anthropic.RateLimitError, 429), True, "rate limiting"),
        (lambda: _status_error(anthropic.NotFoundError, 404), False, "was not found"),
        (lambda: _status_error(anthropic.InternalServerError, 500), True, "HTTP 500"),
        (
            lambda: anthropic.APIConnectionError(
                request=httpx2.Request("POST", "https://api.anthropic.com")
            ),
            True,
            "Could not reach",
        ),
    ],
)
def test_anthropic_errors_become_provider_errors_without_the_key(
    monkeypatch, error, retryable, fragment
):
    _stub(monkeypatch, error())
    with pytest.raises(AIProviderError) as caught:
        registry.get("anthropic").complete(KEY, REQUEST)
    assert caught.value.retryable is retryable
    assert fragment in caught.value.message
    assert "sk-ant-test" not in caught.value.message


def test_anthropic_validate_needs_a_key():
    provider = registry.get("anthropic")
    assert provider.validate(Credentials()) == ["API key is required"]
    assert provider.validate(KEY) == []


# ---------------------------------------------------------------- provider settings


SELF_HOSTED = AIProviderDescriptor(
    id="selfhosted",
    name="Self-hosted",
    fields=(
        FieldSpec("api_key", "API key", secret=True),
        FieldSpec("base_url", "Base URL"),
        FieldSpec("region", "Region", required=False, choices=("in", "eu")),
    ),
    models=(ModelInfo("local-1", "Local", "mid"),),
    default_model="local-1",
)


class SelfHostedProvider(FakeProvider):
    descriptor = SELF_HOSTED

    def __init__(self) -> None:
        super().__init__(["{}"])
        self.seen: list[tuple[str, str]] = []

    def validate(self, credentials: Credentials) -> list[str]:
        return missing_required(SELF_HOSTED, credentials)

    def complete(self, credentials: Credentials, request: AIRequest) -> AIResponse:
        self.seen.append((credentials.get("base_url"), credentials.get("region")))
        return super().complete(credentials, request)


def test_a_provider_can_have_settings_that_are_not_secret(
    client, auth_headers, db, user, monkeypatch
):
    provider = SelfHostedProvider()
    monkeypatch.setitem(registry._REGISTRY, "selfhosted", provider)
    url = "/api/v1/ai/connections"
    base = {"provider_id": "selfhosted", "label": "Mine", "secrets": {"api_key": "SK-LOCAL"}}

    missing = client.post(url, json={**base, "config": {}}, headers=auth_headers)
    assert missing.status_code == 422 and "Base URL is required" in missing.text
    for bad in (
        {"base_url": "http://ai.local", "region": "us"},
        {"base_url": 7},
        {"base_url": "x" * 201},
    ):
        assert (
            client.post(url, json={**base, "config": bad}, headers=auth_headers).status_code == 422
        )
    unknown = client.post(
        url, json={**base, "config": {"base_url": "u", "zone": "1"}}, headers=auth_headers
    )
    assert unknown.status_code == 422 and "zone" in unknown.text

    config = {"base_url": " http://ai.local ", "region": "in", "monthly_token_budget": 1000}
    made = client.post(url, json={**base, "config": config}, headers=auth_headers)
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["config"] == {
        "base_url": "http://ai.local",
        "region": "in",
        "monthly_token_budget": 1000,
    }
    assert "SK-LOCAL" not in made.text and body["secrets_set"] == ["api_key"]

    # The provider receives the settings beside the secret.
    service.run(
        db, user, use_case="strategy_draft", system="s", messages=(AIMessage("user", "hi"),)
    )
    assert provider.seen == [("http://ai.local", "in")]

    # An update replaces the settings but cannot drop a required one.
    dropped = client.patch(
        f"{url}/{body['id']}", json={"config": {"region": "eu"}}, headers=auth_headers
    )
    assert dropped.status_code == 422 and "Base URL is required" in dropped.text
    changed = client.patch(
        f"{url}/{body['id']}",
        json={"config": {"base_url": "http://other.local"}},
        headers=auth_headers,
    )
    assert changed.status_code == 200 and changed.json()["config"] == {
        "base_url": "http://other.local"
    }


def test_a_provider_with_only_a_key_still_refuses_unknown_settings(client, auth_headers, fake):
    fake([])
    body = {
        "provider_id": "fake",
        "label": "x",
        "secrets": {"api_key": "K"},
        "config": {"base_url": "u"},
    }
    response = client.post("/api/v1/ai/connections", json=body, headers=auth_headers)
    assert response.status_code == 422 and "base_url" in response.text
