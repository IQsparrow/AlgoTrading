"""A stand-in for the bridge program in an MT5 terminal (docs/29 section 5).

It builds the same check-in body `mt5/AlgoBridge.mq5` sends, so the backend can be tested without
a terminal. Keep the two in step: a field added to one is added to the other."""

from __future__ import annotations

from typing import Any

CHECK_IN = "/api/v1/mt5/bridge/check-in"


class FakeBridge:
    def __init__(self, client: Any, token: str, *, trade_mode: str = "demo") -> None:
        self.client = client
        self.token = token
        self.trade_mode = trade_mode
        self.balance = "10000.00"
        self.symbol = "EURUSD"
        self.bid, self.ask, self.digits = "1.08012", "1.08020", 5

    def body(self, **over: Any) -> dict[str, Any]:
        body: dict[str, Any] = {
            "token": self.token,
            "bridge_version": "0.1.0",
            "terminal": {
                "build": 4755,
                "connected": True,
                "trade_allowed": True,
                "company": "MetaQuotes Ltd.",
            },
            "account": {
                "login": "51234567",
                "server": "VantageInternational-Demo",
                "name": "Demo Trader",
                "currency": "USD",
                "trade_mode": self.trade_mode,
                "leverage": 500,
                "balance": self.balance,
                "equity": self.balance,
            },
            "quote": {
                "symbol": self.symbol,
                "bid": self.bid,
                "ask": self.ask,
                "time_msc": 1795850000000,
                "digits": self.digits,
            },
        }
        body.update(over)
        return body

    def check_in(self, **over: Any) -> Any:
        return self.client.post(CHECK_IN, json=self.body(**over))
