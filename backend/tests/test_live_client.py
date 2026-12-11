"""Thin Flattrade client (D75, D81): login, allowlist, IP message, redaction."""

from __future__ import annotations

import hashlib
import json

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import ValidationError
from app.live.errors import (
    BrokerIPRejected,
    BrokerRequestFailed,
    EndpointNotAllowed,
    TokenExpired,
    TokenMissing,
)
from app.live.flattrade_api import FlattradeClient, is_ip_refusal, session_hash
from app.live.session import SessionStore


def _settings(**overrides) -> Settings:
    values = {
        "flattrade_api_key": "KEY",
        "flattrade_api_secret": "SECRET",
        "flattrade_expected_ip": "203.0.113.7",
        "flattrade_body_encoding": "form",
        "flattrade_rest_base": "https://piconnect.test/PiConnectAPI/",
        "flattrade_token_url": "https://authapi.test/trade/apitoken",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _client(handler, *, settings: Settings | None = None, store: SessionStore | None = None):
    store = store or SessionStore()
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return FlattradeClient(settings or _settings(), store, http=http), store


def test_session_hash_is_sha256_of_key_code_and_secret_joined():
    assert session_hash("K", "C", "S") == hashlib.sha256(b"KCS").hexdigest()


def test_successful_exchange_stores_the_session_and_sends_the_hash():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"stat": "Ok", "token": "TOK", "client": "UCC1"})

    client, store = _client(handler)
    client.exchange_code("CODE-1")
    assert seen["api_key"] == "KEY"
    assert seen["request_code"] == "CODE-1"
    assert seen["api_secret"] == session_hash("KEY", "CODE-1", "SECRET")
    assert store.current() is not None
    assert store.current().token == "TOK"


def test_refused_exchange_raises_without_echoing_secrets():
    client, _ = _client(lambda r: httpx.Response(200, json={"stat": "Not_Ok", "emsg": "bad code"}))
    with pytest.raises(BrokerRequestFailed) as exc:
        client.exchange_code("CODE-2")
    assert "bad code" in exc.value.message
    assert "SECRET" not in exc.value.message
    assert "CODE-2" not in exc.value.message


def test_forbidden_exchange_names_the_ip_problem():
    client, _ = _client(lambda r: httpx.Response(403, json={}))
    with pytest.raises(BrokerIPRejected) as exc:
        client.exchange_code("CODE-3")
    assert "static IP" in exc.value.message
    assert "203.0.113.7" in exc.value.message


def test_ip_wording_in_the_reply_is_an_ip_refusal_too():
    client, _ = _client(
        lambda r: httpx.Response(200, json={"stat": "Not_Ok", "emsg": "Invalid IP address"})
    )
    with pytest.raises(BrokerIPRejected):
        client.exchange_code("CODE-4")


def test_is_ip_refusal_matches_whole_words_only():
    assert is_ip_refusal(200, "not from a registered IP")
    assert not is_ip_refusal(200, "ipsum dolor")
    assert is_ip_refusal(401, "")


def test_exchange_without_key_or_secret_is_a_validation_error():
    client, _ = _client(lambda r: httpx.Response(200), settings=_settings(flattrade_api_key=""))
    with pytest.raises(ValidationError):
        client.exchange_code("CODE-5")


def test_network_failure_during_exchange_is_a_broker_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client, _ = _client(handler)
    with pytest.raises(BrokerRequestFailed):
        client.exchange_code("CODE-6")


def test_calls_outside_the_market_data_allowlist_are_refused_first():
    client, store = _client(lambda r: httpx.Response(200))
    store.store(token="TOK", client="UCC1")
    for endpoint in ("PlaceOrder", "ModifyOrder", "CancelOrder", "PositionBook", "Limits"):
        with pytest.raises(EndpointNotAllowed):
            client.call(endpoint, {})


def test_call_without_a_valid_session_says_reconnect():
    client, _ = _client(lambda r: httpx.Response(200))
    with pytest.raises(TokenMissing):
        client.call("GetQuotes", {"exch": "NFO", "token": "35001"})


def test_market_data_call_uses_form_encoding_and_the_session_token():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content.decode()
        return httpx.Response(200, json={"stat": "Ok", "lp": "100.5"})

    client, store = _client(handler)
    store.store(token="TOK-A", client="UCC1")
    data = client.call("GetQuotes", {"exch": "NFO", "token": "35001"})
    assert data["lp"] == "100.5"
    assert seen["url"] == "https://piconnect.test/PiConnectAPI/GetQuotes"
    assert "jKey=TOK-A" in seen["body"]
    assert "jData=" in seen["body"]


def test_form_body_is_raw_json_text_not_url_encoded():
    """Flattrade parses jData as raw JSON text; a URL-encoded body is refused (docs/20 s15)."""
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content
        seen["type"] = request.headers.get("content-type")
        return httpx.Response(200, json={"stat": "Ok", "lp": "1"})

    client, store = _client(handler)
    store.store(token="TOK-A", client="UCC1")
    client.call("GetQuotes", {"exch": "NSE", "token": "26000"})
    assert seen["body"] == b'jData={"uid":"UCC1","exch":"NSE","token":"26000"}&jKey=TOK-A'
    assert b"%7B" not in seen["body"] and b"%22" not in seen["body"]
    assert seen["type"] is None  # as the official client: no form content type is declared


def test_json_encoding_is_available_for_the_real_check():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"stat": "Ok"})

    client, store = _client(handler, settings=_settings(flattrade_body_encoding="json"))
    store.store(token="TOK-B", client="UCC1")
    client.call("TPSeries", {"exch": "NFO", "token": "35001"})
    assert seen["body"]["jKey"] == "TOK-B"
    assert seen["body"]["jData"]["uid"] == "UCC1"


def test_session_expired_reply_clears_the_session_and_says_so():
    client, store = _client(
        lambda r: httpx.Response(200, json={"stat": "Not_Ok", "emsg": "Session Expired : x"})
    )
    store.store(token="TOK-C", client="UCC1")
    with pytest.raises(TokenExpired):
        client.call("GetQuotes", {"exch": "NFO", "token": "35001"})
    assert store.current() is None


def test_other_failures_do_not_leak_the_token():
    client, store = _client(
        lambda r: httpx.Response(200, json={"stat": "Not_Ok", "emsg": "no data"})
    )
    store.store(token="TOK-SECRET-D", client="UCC1")
    with pytest.raises(BrokerRequestFailed) as exc:
        client.call("GetQuotes", {"exch": "NFO", "token": "35001"})
    assert "no data" in exc.value.message
    assert "TOK-SECRET-D" not in exc.value.message


def test_array_replies_such_as_the_time_series_come_back_as_rows():
    rows = [{"stat": "Ok", "time": "26-11-2026 09:30:00", "intc": "101.5"}]
    client, store = _client(lambda r: httpx.Response(200, json=rows))
    store.store(token="TOK-ROWS", client="UCC1")
    assert client.call("TPSeries", {"exch": "NFO", "token": "35001", "intrv": "1"}) == rows


def test_scrip_master_download_needs_a_configured_url():
    client, _ = _client(lambda r: httpx.Response(200, text="x"))
    with pytest.raises(ValidationError):
        client.download_scrip_master()


def test_scrip_master_download_returns_the_text_or_fails_loudly():
    url = "https://files.test/NFO.csv"
    client, _ = _client(
        lambda r: httpx.Response(200, text="a,b\n1,2\n"),
        settings=_settings(flattrade_scrip_master_url_nfo=url),
    )
    assert client.download_scrip_master().startswith("a,b")
    failing, _ = _client(
        lambda r: httpx.Response(503, text="down"),
        settings=_settings(flattrade_scrip_master_url_nfo=url),
    )
    with pytest.raises(BrokerRequestFailed):
        failing.download_scrip_master()
