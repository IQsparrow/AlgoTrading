"""A stand-in for the bridge program in an MT5 terminal (docs/29 section 5).

It builds the same bodies `mt5/AlgoBridge.mq5` sends, so the backend can be tested without a
terminal. Keep the two in step: a field added to one is added to the other. `cycle()` does what
the bridge does after each check-in: it reads the reply's "want" and answers it with the symbol
list, the requested bars or the deals."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

BRIDGE = "/api/v1/mt5/bridge"
CHECK_IN = f"{BRIDGE}/check-in"
SYMBOLS = f"{BRIDGE}/symbols"
HISTORY = f"{BRIDGE}/history"
DEALS = f"{BRIDGE}/deals"

TIMEFRAME_SECONDS = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}
SYMBOL_CHUNK = 200
BAR_CHUNK = 1000
DEAL_CHUNK = 500
WEEK = {day: [["00:00", "24:00"]] for day in ("mon", "tue", "wed", "thu", "fri")}


def symbol(name: str, *, path: str | None = None, digits: int = 5, **over: Any) -> dict[str, Any]:
    """One symbol as the bridge reports it."""
    point = "1" if digits == 0 else "0." + "0" * (digits - 1) + "1"
    body: dict[str, Any] = {
        "name": name,
        "path": path if path is not None else f"Forex\\Majors\\{name}",
        "description": f"{name} description",
        "digits": digits,
        "point": point,
        "contract_size": "100000",
        "tick_size": point,
        "tick_value": "1",
        "volume_min": "0.01",
        "volume_max": "100",
        "volume_step": "0.01",
        "currency_base": "EUR",
        "currency_profit": "USD",
        "currency_margin": "EUR",
        "trade_mode": 4,
        "calc_mode": 0,
        "swap_mode": 1,
        "swap_long": "-6.5",
        "swap_short": "1.2",
        "stops_level": 0,
        "sessions": {**WEEK, "sat": [], "sun": []},
    }
    body.update(over)
    return body


def position(ticket: int, name: str = "EURUSD.m", **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "ticket": ticket,
        "symbol": name,
        "side": "buy",
        "volume": "0.10",
        "price_open": "1.08000",
        "sl": "1.07500",
        "tp": "0",
        "price_current": "1.08100",
        "swap": "0.00",
        "profit": "10.00",
        "time_msc": 1795850000000,
        "magic": 0,
        "comment": "by hand",
    }
    body.update(over)
    return body


def pending(ticket: int, name: str = "EURUSD.m", **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "ticket": ticket,
        "symbol": name,
        "type": "buy_limit",
        "volume": "0.10",
        "price": "1.07000",
        "sl": "0",
        "tp": "0",
        "time_setup_msc": 1795850000000,
        "expiration": 0,
        "magic": 0,
        "comment": "",
    }
    body.update(over)
    return body


def deal(ticket: int, **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "ticket": ticket,
        "order": ticket + 1000,
        "position_id": ticket + 2000,
        "symbol": "EURUSD.m",
        "type": "buy",
        "entry": "in",
        "volume": "0.10",
        "price": "1.08000",
        "commission": "-0.70",
        "swap": "0.00",
        "profit": "0.00",
        "time_msc": 1795850000000 + ticket,
        "magic": 0,
        "comment": "",
    }
    body.update(over)
    return body


def epoch(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> int:
    return int(datetime(year, month, day, hour, minute, tzinfo=UTC).timestamp())


def make_bars(
    name: str, timeframe: str, first: int, last: int, *, now: int
) -> list[dict[str, Any]]:
    """Closed bars in [first, last], bid prices from a fixed formula. Like the real bridge, a
    bar that is still forming is left out."""
    seconds = TIMEFRAME_SECONDS[timeframe]
    out: list[dict[str, Any]] = []
    t = first - first % seconds
    while t <= last:
        if t >= first and t + seconds <= now:
            step = Decimal((t // seconds) % 50) / Decimal(100000)
            bid = Decimal("1.10000") + step
            out.append(
                {
                    "time": t,
                    "open": format(bid, "f"),
                    "high": format(bid + Decimal("0.00030"), "f"),
                    "low": format(bid - Decimal("0.00020"), "f"),
                    "close": format(bid + Decimal("0.00010"), "f"),
                    "tick_volume": 100 + (t // seconds) % 7,
                    "spread": 20,
                }
            )
        t += seconds
    return out


class FakeBridge:
    def __init__(self, client: Any, token: str, *, trade_mode: str = "demo") -> None:
        self.client = client
        self.token = token
        self.trade_mode = trade_mode
        self.balance = "10000.00"
        self.symbol = "EURUSD"
        self.bid, self.ask, self.digits = "1.08012", "1.08020", 5
        self.login, self.server = "51234567", "VantageInternational-Demo"
        self.offset = 7200
        self.symbols = [
            symbol("XAUUSD.m", digits=2),
            symbol("EURUSD.m"),
            symbol("USDJPY.m", digits=3),
        ]
        self.ticks: dict[str, dict[str, Any]] = {}
        self.watch: list[str] = []  # what the last reply asked to watch
        self.positions: list[dict[str, Any]] = []
        self.orders: list[dict[str, Any]] = []
        self.deals: list[dict[str, Any]] = []
        self.bars_now = int(datetime.now(UTC).timestamp())
        self.sent_history: list[dict[str, Any]] = []

    # ---------------------------------------------------------------- check-in

    def tick(
        self, name: str, bid: str, ask: str, digits: int = 5, time_msc: int | None = None
    ) -> None:
        now_ms = int(datetime.now(UTC).timestamp() * 1000)
        self.ticks[name] = {
            "symbol": name,
            "bid": bid,
            "ask": ask,
            "time_msc": now_ms if time_msc is None else time_msc,
            "digits": digits,
        }

    def body(self, **over: Any) -> dict[str, Any]:
        body: dict[str, Any] = {
            "token": self.token,
            "bridge_version": "0.2.0",
            "server_utc_offset_seconds": self.offset,
            "terminal": {
                "build": 4755,
                "connected": True,
                "trade_allowed": True,
                "company": "MetaQuotes Ltd.",
            },
            "account": {
                "login": self.login,
                "server": self.server,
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
            "quotes": [self.ticks[n] for n in self.watch if n in self.ticks],
            "positions": self.positions,
            "orders": self.orders,
            "deals_total": len(self.deals),
        }
        body.update(over)
        return body

    def check_in(self, **over: Any) -> Any:
        answer = self.client.post(CHECK_IN, json=self.body(**over))
        if answer.status_code == 200:
            self.watch = list(answer.json()["want"]["watch"])
        return answer

    # ---------------------------------------------------------------- the calls a reply asks for

    def send_symbols(self, symbols: list[dict[str, Any]] | None = None) -> list[Any]:
        items = self.symbols if symbols is None else symbols
        chunks = max(1, -(-len(items) // SYMBOL_CHUNK))
        return [
            self.client.post(
                SYMBOLS,
                json={
                    "token": self.token,
                    "chunk": i,
                    "chunks": chunks,
                    "symbols": items[i * SYMBOL_CHUNK : (i + 1) * SYMBOL_CHUNK],
                },
            )
            for i in range(chunks)
        ]

    def send_history(
        self, request: dict[str, Any], bars: list[dict[str, Any]] | None = None
    ) -> list[Any]:
        if bars is None:
            bars = make_bars(
                request["symbol"],
                request["timeframe"],
                request["from"],
                request["to"],
                now=self.bars_now,
            )
        pieces = [bars[i : i + BAR_CHUNK] for i in range(0, len(bars), BAR_CHUNK)] or [[]]
        answers = []
        for i, piece in enumerate(pieces):
            answers.append(
                self.client.post(
                    HISTORY,
                    json={
                        "token": self.token,
                        "request_id": request["request_id"],
                        "chunk": i,
                        "done": i == len(pieces) - 1,
                        "bars": piece,
                    },
                )
            )
        return answers

    def send_deals(self, from_msc: int = 0, deals: list[dict[str, Any]] | None = None) -> list[Any]:
        items = [d for d in (self.deals if deals is None else deals) if d["time_msc"] >= from_msc]
        return [
            self.client.post(DEALS, json={"token": self.token, "deals": items[i : i + DEAL_CHUNK]})
            for i in range(0, len(items), DEAL_CHUNK)
        ]

    def cycle(self) -> dict[str, Any]:
        """One timer event of the real bridge: check in, then answer what the reply wants."""
        answer = self.check_in()
        assert answer.status_code == 200, answer.text
        want = answer.json()["want"]
        if want["symbols"]:
            for sent in self.send_symbols():
                assert sent.status_code == 200, sent.text
        for request in want["history"]:
            self.sent_history.append(request)
            for sent in self.send_history(request):
                assert sent.status_code == 200, sent.text
        if want["deals_from_msc"] is not None:
            for sent in self.send_deals(want["deals_from_msc"]):
                assert sent.status_code == 200, sent.text
        result: dict[str, Any] = answer.json()
        return result
