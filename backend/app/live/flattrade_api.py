"""Thin client over the documented Flattrade Pi Connect endpoints (D75, docs/20 section 2).

Every REST call goes through `FlattradeClient.call`, which refuses any endpoint outside
ALLOWED_ENDPOINTS. There is no method for orders, modifications, cancels, positions, funds, or
alerts. The live feed uses only market data.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Final

import httpx

from app.core.config import Settings
from app.core.errors import ValidationError
from app.data.adapters.broker import CompositeLimiter
from app.live.errors import (
    BrokerIPRejected,
    BrokerRequestFailed,
    EndpointNotAllowed,
    TokenExpired,
    TokenMissing,
)
from app.live.session import SessionStore

ALLOWED_ENDPOINTS: Final = frozenset(
    {
        "UserDetails",
        "SearchScrip",
        "GetSecurityInfo",
        "GetQuotes",
        "GetOptionChain",
        "TPSeries",
        "EODChartData",
        "GetIndexList",
    }
)
_IP_HINT = re.compile(r"\bip\b|static ip|ip address", re.IGNORECASE)
_EXPIRED = re.compile(r"session expired|invalid session", re.IGNORECASE)
_MAX_REASON = 160


def session_hash(api_key: str, request_code: str, api_secret: str) -> str:
    """SHA-256 hex of key, code and secret joined with no separator (gettoken.py)."""
    return hashlib.sha256(f"{api_key}{request_code}{api_secret}".encode()).hexdigest()


def is_ip_refusal(status_code: int, reason: str) -> bool:
    return status_code in (401, 403) or bool(_IP_HINT.search(reason))


def _reply(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return {}


def _reason(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    return str(data.get("emsg", ""))[:_MAX_REASON]


class FlattradeClient:
    def __init__(
        self,
        settings: Settings,
        session: SessionStore,
        *,
        http: httpx.Client | None = None,
        limiter: CompositeLimiter | None = None,
    ) -> None:
        self._settings = settings
        self._session = session
        self._http = http or httpx.Client(timeout=10.0)
        self._limiter = limiter or CompositeLimiter(per_second=40, per_minute=200)

    def exchange_code(self, request_code: str) -> None:
        """Exchange the one-time code for a session and store it in memory. Logs nothing secret."""
        key = self._settings.flattrade_api_key
        secret = self._settings.flattrade_api_secret.get_secret_value()
        if not key or not secret:
            raise ValidationError("FLATTRADE_API_KEY and FLATTRADE_API_SECRET must be set in .env")
        payload = {
            "api_key": key,
            "request_code": request_code,
            "api_secret": session_hash(key, request_code, secret),
        }
        try:
            response = self._http.post(self._settings.flattrade_token_url, json=payload)
        except httpx.HTTPError as exc:
            raise BrokerRequestFailed("could not reach the Flattrade token service") from exc
        data = _reply(response)
        if is_ip_refusal(response.status_code, _reason(data)):
            raise BrokerIPRejected(self._ip_message())
        if data.get("stat") != "Ok" or not data.get("token"):
            raise BrokerRequestFailed(
                f"Flattrade refused the login: {_reason(data) or 'no reason given'}"
            )
        self._session.store(token=str(data["token"]), client=str(data.get("client", "")))

    def call(self, endpoint: str, values: dict[str, Any]) -> Any:
        """POST a market-data request. Returns the JSON object or array; raises on failure."""
        if endpoint not in ALLOWED_ENDPOINTS:
            raise EndpointNotAllowed(f"{endpoint} is not a market-data endpoint (D75)")
        session = self._session.current()
        if session is None:
            raise TokenMissing()
        body = {"uid": session.client, **values}
        url = self._settings.flattrade_rest_base.rstrip("/") + "/" + endpoint
        self._limiter.acquire()
        try:
            response = self._post(url, body, session.token)
        except httpx.HTTPError as exc:
            raise BrokerRequestFailed(f"{endpoint}: network error") from exc
        data = _reply(response)
        failed = isinstance(data, dict) and data.get("stat") == "Not_Ok"
        if failed or response.status_code >= 400:
            reason = _reason(data)
            if _EXPIRED.search(reason):
                self._session.clear()
                raise TokenExpired()
            raise BrokerRequestFailed(
                f"{endpoint} failed: {reason or f'HTTP {response.status_code}'}"
            )
        return data

    def _post(self, url: str, body: dict[str, Any], token: str) -> httpx.Response:
        encoding = self._settings.flattrade_body_encoding
        if encoding == "form":
            return self._http.post(
                url, data={"jData": json.dumps(body, separators=(",", ":")), "jKey": token}
            )
        if encoding == "json":
            return self._http.post(url, json={"jData": body, "jKey": token})
        raise ValidationError("FLATTRADE_BODY_ENCODING must be form or json")

    def download_scrip_master(self) -> str:
        """Fetch the NFO scrip master text from the configured URL (one call per day, D80 job)."""
        url = self._settings.flattrade_scrip_master_url_nfo
        if not url:
            raise ValidationError(
                "FLATTRADE_SCRIP_MASTER_URL_NFO is not set; confirm the URL in docs/20 section 7"
            )
        try:
            response = self._http.get(url)
        except httpx.HTTPError as exc:
            raise BrokerRequestFailed("could not download the NFO scrip master") from exc
        if response.status_code != 200:
            raise BrokerRequestFailed(f"scrip master download returned HTTP {response.status_code}")
        return response.text

    def _ip_message(self) -> str:
        expected = self._settings.flattrade_expected_ip or "not set (FLATTRADE_EXPECTED_IP)"
        return (
            "Flattrade refused the login from this server's IP address. The static IP registered "
            "on the API key must be this server's outbound IP. "
            f"Expected IP: {expected}. See docs/20 section 1."
        )
