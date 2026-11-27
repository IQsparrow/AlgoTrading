"""Paper only (D75): the live path has no order placement. Checked on the client, the feed, the
runner, and the allowlist, and by scanning the live source for order endpoints and functions."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import app.brokers as brokers_package
import app.live as live_package
from app.brokers.contract import BrokerIntegration, Capability
from app.live.feed import FlattradeFeed
from app.live.flattrade_api import ALLOWED_ENDPOINTS, FlattradeClient
from app.live.runner import LiveRunner

FORBIDDEN_ENDPOINTS = frozenset(
    {
        "PlaceOrder",
        "ModifyOrder",
        "CancelOrder",
        "ExitSNOOrder",
        "PlaceGTTOrder",
        "ModifyGTTOrder",
        "CancelGTTOrder",
        "PlaceOCOOrder",
        "ModifyOCOOrder",
        "CancelOCOOrder",
        "ProductConversion",
        "GetOrderMargin",
        "GetBasketMargin",
        "OrderBook",
        "TradeBook",
        "PositionBook",
        "Holdings",
        "Limits",
        "SetAlert",
        "CancelAlert",
        "ModifyAlert",
    }
)
ORDER_NAME = re.compile(
    r"place|modify|cancel|exit_order|basket|gtt|oco|convert|order|margin", re.IGNORECASE
)
LIVE_DIR = Path(live_package.__file__).parent
BROKERS_DIR = Path(brokers_package.__file__).parent


def _public(obj: object) -> list[str]:
    return [name for name in dir(obj) if not name.startswith("_")]


def test_the_client_has_only_login_market_data_and_scrip_master_methods():
    # login_url only builds the address of the broker's login page (D90); it sends nothing.
    assert sorted(_public(FlattradeClient)) == [
        "call",
        "download_scrip_master",
        "exchange_code",
        "login_url",
    ]


def test_the_feed_and_the_runner_expose_no_order_surface():
    for obj in (FlattradeFeed, LiveRunner):
        assert [n for n in _public(obj) if ORDER_NAME.search(n)] == []


def test_the_market_data_allowlist_contains_no_order_or_account_endpoint():
    assert ALLOWED_ENDPOINTS.isdisjoint(FORBIDDEN_ENDPOINTS)
    assert "GetQuotes" in ALLOWED_ENDPOINTS
    assert "TPSeries" in ALLOWED_ENDPOINTS


def test_no_live_module_names_an_order_endpoint():
    for path in [*LIVE_DIR.glob("*.py"), *BROKERS_DIR.glob("*.py")]:
        text = path.read_text(encoding="utf-8")
        for endpoint in FORBIDDEN_ENDPOINTS:
            assert not re.search(rf"\b{endpoint}\b", text), f"{path.name} names {endpoint}"


def test_no_live_function_is_named_for_an_order_action():
    offenders: list[str] = []
    for path in [*LIVE_DIR.glob("*.py"), *BROKERS_DIR.glob("*.py")]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if ORDER_NAME.search(node.name):
                    offenders.append(f"{path.name}:{node.name}")
    assert offenders == []


def test_the_broker_contract_has_no_order_method_or_capability():
    """D90 keeps D75: a broker integration is market data only."""
    assert [n for n in _public(BrokerIntegration) if ORDER_NAME.search(n)] == []
    assert [c.value for c in Capability if ORDER_NAME.search(c.value)] == []
