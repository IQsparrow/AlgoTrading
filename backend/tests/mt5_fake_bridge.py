"""A stand-in for the bridge program in an MT5 terminal (docs/29 section 5).

It builds the same bodies `mt5/AlgoBridge.mq5` sends, so the backend can be tested without a
terminal. Keep the two in step: a field added to one is added to the other. `cycle()` does what
the bridge does after each check-in: it reads the reply's "want" and answers it with the symbol
list, the requested bars or the deals."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

BRIDGE = "/api/v1/mt5/bridge"
CHECK_IN = f"{BRIDGE}/check-in"
SYMBOLS = f"{BRIDGE}/symbols"
HISTORY = f"{BRIDGE}/history"
DEALS = f"{BRIDGE}/deals"
BARS = f"{BRIDGE}/bars"
RESULTS = f"{BRIDGE}/order-results"
MAGIC = 20261203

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


def _app_now() -> datetime:
    from app.api import mt5 as api

    return api.now_utc()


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
        self.margin_mode: str | None = "hedging"
        self.want_bars: list[dict[str, Any]] = []  # what the last reply asked closed bars for
        self.symbols = [
            symbol("XAUUSD.m", digits=2),
            symbol("EURUSD.m"),
            symbol("USDJPY.m", digits=3),
        ]
        self.ticks: dict[str, dict[str, Any]] = {}
        self.live_ticks: set[str] = set()  # ticks given no time keep ticking with the clock
        self.watch: list[str] = []  # what the last reply asked to watch
        self.positions: list[dict[str, Any]] = []
        self.orders: list[dict[str, Any]] = []
        self.deals: list[dict[str, Any]] = []
        self.bars_now = int(datetime.now(UTC).timestamp())
        # The terminal's clock in milliseconds; a test with a frozen clock replaces it.
        # It follows the app's clock, so a test that freezes the clock gets matching tick times.
        self.now_ms: Callable[[], int] = lambda: int(_app_now().timestamp() * 1000)
        self.sent_history: list[dict[str, Any]] = []
        # Step 2: what the real bridge keeps for trading: its inputs, counters and carried-out ids.
        self.trading_allowed = True
        self.max_lots = Decimal("0.10")
        self.max_positions = 5
        self.done_ids: set[str] = set()
        self.next_ticket = 9000
        self.done = 0
        self.refused = 0
        self.last = ""
        self.results: list[dict[str, Any]] = []

    # ---------------------------------------------------------------- check-in

    def tick(
        self, name: str, bid: str, ask: str, digits: int = 5, time_msc: int | None = None
    ) -> None:
        now_ms = self.now_ms()
        self.ticks[name] = {
            "symbol": name,
            "bid": bid,
            "ask": ask,
            # The terminal stamps ticks in broker server time: UTC plus the offset.
            "time_msc": now_ms + self.offset * 1000 if time_msc is None else time_msc,
            "digits": digits,
        }
        if time_msc is None:
            self.live_ticks.add(name)
        else:
            self.live_ticks.discard(name)

    def _quotes(self) -> list[dict[str, Any]]:
        out = []
        for name in self.watch:
            if name not in self.ticks:
                continue
            tick = dict(self.ticks[name])
            if name in self.live_ticks:
                tick["time_msc"] = self.now_ms() + self.offset * 1000
            out.append(tick)
        return out

    def body(self, **over: Any) -> dict[str, Any]:
        body: dict[str, Any] = {
            "token": self.token,
            "bridge_version": "0.4.0",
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
            "quotes": self._quotes(),
            "positions": self.positions,
            "orders": self.orders,
            "deals_total": len(self.deals),
            "trading": {
                "allowed": self.trading_allowed,
                "max_lots_per_order": format(self.max_lots, "f"),
                "max_open_positions": self.max_positions,
                "done": self.done,
                "refused": self.refused,
                "last": self.last,
            },
        }
        if self.margin_mode is not None:
            body["account"]["margin_mode"] = self.margin_mode
        body.update(over)
        return body

    def check_in(self, **over: Any) -> Any:
        answer = self.client.post(CHECK_IN, json=self.body(**over))
        if answer.status_code == 200:
            self.watch = list(answer.json()["want"]["watch"])
            self.want_bars = list(answer.json()["want"].get("bars", []))
        return answer

    # ---------------------------------------------------------------- live bars (step 3)

    def send_bars(self, name: str, timeframe: str, bars: list[dict[str, Any]]) -> Any:
        return self.client.post(
            BARS, json={"token": self.token, "symbol": name, "timeframe": timeframe, "bars": bars}
        )

    def closed_bar(
        self, name: str, timeframe: str, opened: int, close: str = "1.10010", spread: int = 20
    ) -> dict[str, Any]:
        """One closed bar (bid prices) opening at `opened`, with the given close."""
        bid = Decimal(close)
        return {
            "time": opened,
            "open": format(bid - Decimal("0.00010"), "f"),
            "high": format(bid + Decimal("0.00030"), "f"),
            "low": format(bid - Decimal("0.00020"), "f"),
            "close": close,
            "tick_volume": 100,
            "spread": spread,
        }

    def stop_hit(self, ticket: int, price: str, how: str = "sl") -> None:
        """The broker closes a position at its stop or target: it leaves the list and an
        out deal appears, with the comment MT5 gives such a deal."""
        found = next(p for p in self.positions if p["ticket"] == ticket)
        self.positions.remove(found)
        self.next_ticket += 1
        self.deals.append(
            deal(
                self.next_ticket + 5000,
                order=self.next_ticket,
                position_id=ticket,
                symbol=found["symbol"],
                type="sell" if found["side"] == "buy" else "buy",
                entry="out",
                volume=found["volume"],
                price=price,
                profit="-5.00",
                comment=f"[{how} {price}]",
                time_msc=self.now_ms(),
            )
        )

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

    def cycle(self, *, carry_orders: bool = True) -> dict[str, Any]:
        """One timer event of the real bridge: check in, carry out the orders in the reply, then
        answer what the reply wants."""
        answer = self.check_in()
        assert answer.status_code == 200, answer.text
        for order in answer.json()["orders"] if carry_orders else []:
            self.carry_out(order)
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

    # ---------------------------------------------------------------- orders (step 2)

    def _digits(self, name: str) -> int:
        return next((s["digits"] for s in self.symbols if s["name"] == name), 5)

    def _text(self, value: str | None, name: str) -> str:
        if value is None:
            return "0"
        digits = self._digits(name)
        return format(Decimal(value).quantize(Decimal(1).scaleb(-digits)), "f")

    def report(
        self,
        order_id: str,
        outcome: str,
        message: str,
        *,
        retcode: int = 10009,
        order_ticket: int = 0,
        deal_ticket: int = 0,
        price: str = "0",
        volume: str = "0",
    ) -> Any:
        body = {
            "token": self.token,
            "id": order_id,
            "outcome": outcome,
            "retcode": retcode,
            "message": message,
            "order_ticket": order_ticket,
            "deal_ticket": deal_ticket,
            "price": price,
            "volume": volume,
            "time_msc": self.now_ms(),
        }
        self.results.append(body)
        return self.client.post(RESULTS, json=body)

    def _refuse(self, order: dict[str, Any], why: str, *, outcome: str = "rejected") -> Any:
        self.refused += 1
        self.last = f"refused: {why}"[:100]
        return self.report(order["id"], outcome, why, retcode=0)

    def carry_out(
        self, order: dict[str, Any], *, answer: bool = True, late_ms: int = 0
    ) -> Any | None:
        """What the real bridge does with an order in a reply: refuse it for the same reasons it
        does (trading input off, account not demo, expired, id already carried out, a limit of its
        own, symbol unknown), else apply it to this fake terminal and report the result. With
        `answer=False` the result is never sent (the app must then settle the order itself)."""
        name = order["symbol"]
        if not self.trading_allowed:
            return self._refuse(order, "trading is switched off in the bridge")
        if self.trade_mode != "demo":
            return self._refuse(order, "the account is not a demo account")
        if order["expires_in_ms"] - late_ms <= 0:
            return self._refuse(
                order, "the order expired before it could be carried out", outcome="expired"
            )
        if order["id"] in self.done_ids:
            return self._refuse(order, "this order id was already carried out")
        if not any(s["name"] == name for s in self.symbols):
            return self._refuse(order, "symbol not found")
        volume = Decimal(order["volume"]) if order["volume"] else Decimal(0)
        opening = order["action"] in ("market", "limit", "stop")
        if opening and volume > self.max_lots:
            return self._refuse(order, "over the bridge's largest lots per order")
        if opening and len(self.positions) >= self.max_positions:
            return self._refuse(order, "over the bridge's largest open positions")
        self.done_ids.add(order["id"])
        result = self._apply(order)
        self.done += 1
        self.last = f"{order['action']} {name} done"[:100]
        if not answer:
            return None
        return self.report(order["id"], "done", "Request executed", **result)

    def _apply(self, order: dict[str, Any]) -> dict[str, Any]:
        action, name, tag = order["action"], order["symbol"], order["comment"]
        now_ms = self.now_ms()
        tick = self.ticks.get(name, {"bid": "1.08012", "ask": "1.08020"})
        self.next_ticket += 1
        ticket = self.next_ticket
        if action == "market":
            price = tick["ask"] if order["side"] == "buy" else tick["bid"]
            self.positions.append(
                position(
                    ticket,
                    name,
                    side=order["side"],
                    volume=order["volume"],
                    price_open=price,
                    sl=self._text(order["sl"], name),
                    tp=self._text(order["tp"], name),
                    price_current=price,
                    profit="0.00",
                    time_msc=now_ms,
                    magic=MAGIC,
                    comment=tag,
                )
            )
            return self._deal(order, ticket, "in", price, order["volume"], ticket)
        if action in ("limit", "stop"):
            kind = f"{order['side']}_{action}"
            self.orders.append(
                pending(
                    ticket,
                    name,
                    type=kind,
                    volume=order["volume"],
                    price=self._text(order["price"], name),
                    sl=self._text(order["sl"], name),
                    tp=self._text(order["tp"], name),
                    time_setup_msc=now_ms,
                    magic=MAGIC,
                    comment=tag,
                )
            )
            return {"order_ticket": ticket, "price": order["price"], "volume": order["volume"]}
        if action == "modify_position":
            for p in self.positions:
                if p["ticket"] == order["position_ticket"]:
                    p["sl"], p["tp"] = self._text(order["sl"], name), self._text(order["tp"], name)
            return {}
        if action == "modify_order":
            for o in self.orders:
                if o["ticket"] == order["order_ticket"]:
                    o["price"] = self._text(order["price"], name)
                    o["sl"], o["tp"] = self._text(order["sl"], name), self._text(order["tp"], name)
            return {}
        if action == "cancel_order":
            self.orders = [o for o in self.orders if o["ticket"] != order["order_ticket"]]
            return {}
        # close_position, whole or part
        price = tick["bid"] if order["side"] == "sell" else tick["ask"]
        for p in list(self.positions):
            if p["ticket"] == order["position_ticket"]:
                left = Decimal(p["volume"]) - Decimal(order["volume"])
                if left > 0:
                    p["volume"] = format(left, "f")
                else:
                    self.positions.remove(p)
        return self._deal(
            order, ticket, "out", price, order["volume"], order["position_ticket"] or ticket
        )

    def _deal(
        self,
        order: dict[str, Any],
        ticket: int,
        entry: str,
        price: str,
        volume: str,
        position_id: int,
    ) -> dict[str, Any]:
        self.deals.append(
            deal(
                ticket + 5000,
                order=ticket,
                position_id=position_id,
                symbol=order["symbol"],
                type=order["side"],
                entry=entry,
                volume=volume,
                price=price,
                magic=MAGIC,
                comment=order["comment"],
                time_msc=self.now_ms(),
            )
        )
        return {
            "order_ticket": ticket,
            "deal_ticket": ticket + 5000,
            "price": price,
            "volume": volume,
        }
