"""Built-in strategy templates (docs/06 `strategy_templates`). Served from code in Phase 1."""

from __future__ import annotations

import copy
from typing import Any

TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "ema_cross_rsi",
        "name": "EMA 9/21 cross + RSI 14",
        "category": "trend",
        "description": (
            "Long when EMA 9 crosses above EMA 21 while RSI 14 is above 50. "
            "Entries only from 09:15 to 15:15 IST. "
            "Exit when EMA 9 crosses below EMA 21."
        ),
        "dsl_json": {
            "dsl_schema_version": "1.0",
            "meta": {
                "name": "EMA 9/21 cross + RSI 14",
                "description": "Trend-following EMA crossover confirmed by RSI momentum.",
            },
            "context": {"timeframe": "15m", "session_filter": {"start": "09:15", "end": "15:15"}},
            "indicators": [
                {"id": "ema_fast", "type": "EMA", "params": {"period": 9}},
                {"id": "ema_slow", "type": "EMA", "params": {"period": 21}},
                {"id": "rsi14", "type": "RSI", "params": {"period": 14}},
            ],
            "entry": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {
                        "type": "crossover",
                        "left": "ema_fast",
                        "right": "ema_slow",
                        "direction": "above",
                    },
                    {"type": "compare", "left": "rsi14", "op": ">", "right": {"const": "50"}},
                ],
            },
            "exit": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {
                        "type": "crossover",
                        "left": "ema_fast",
                        "right": "ema_slow",
                        "direction": "below",
                    },
                ],
            },
            "risk": {
                "position_sizing": {"method": "percent_capital", "value": "10"},
                "stop_loss": {"method": "percent", "value": "1.5"},
                "target": {"method": "rr", "value": "2"},
                "trailing_stop": {"enabled": False},
            },
        },
    },
    {
        "id": "synthetic_atm_call",
        "name": "Synthetic ATM call (exercise only)",
        "category": "options",
        "description": (
            "Buys the current-week ATM call sized from premium. ATM uses the decision-bar close of "
            "the synthetic underlying. Premiums and margin rates are placeholders "
            "(RATES_TO_REVIEW), not a live chain."
        ),
        "dsl_json": {
            "dsl_schema_version": "1.2",
            "meta": {
                "name": "Synthetic ATM call",
                "description": "Exercise the option path. Not a live chain.",
            },
            "context": {"timeframe": "15m", "session_filter": {"start": "09:15", "end": "15:15"}},
            "option": {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"},
            "indicators": [],
            "entry": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}
                ],
            },
            "exit": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {"type": "compare", "left": "close", "op": "<", "right": {"const": "0"}}
                ],
            },
            "risk": {
                "position_sizing": {"method": "percent_capital", "value": "10"},
                "stop_loss": {"method": "percent", "value": "25"},
                "trailing_stop": {"enabled": False},
            },
        },
    },
    {
        "id": "manual_signals",
        "name": "Manual and outside signals (risk settings only)",
        "category": "signals",
        "description": (
            "For a deployment whose signals come from outside: your own Enter and Exit buttons, "
            "a webhook, or later a Telegram reader. The entry and exit rules below never fire and "
            "are not used; this strategy supplies the timeframe, the entry session, the time "
            "exit, the position size, the stop and the trailing stop. Deploy it with "
            "\"Signals come from: outside signals\"."
        ),
        "dsl_json": {
            "dsl_schema_version": "1.3",
            "meta": {
                "name": "Manual and outside signals",
                "description": "Risk settings for trades entered by hand or by an outside signal.",
            },
            "context": {
                "timeframe": "5m",
                "session_filter": {"start": "09:20", "end": "15:00"},
                "exit_time": "15:15",
            },
            "indicators": [],
            "entry": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {"type": "compare", "left": "close", "op": "<", "right": {"const": "0"}}
                ],
            },
            "exit": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {"type": "compare", "left": "close", "op": "<", "right": {"const": "0"}}
                ],
            },
            "risk": {
                "position_sizing": {"method": "percent_capital", "value": "10"},
                "stop_loss": {"method": "percent", "value": "1"},
                "trailing_stop": {"enabled": True, "method": "percent", "value": "1"},
            },
        },
    },
    {
        "id": "premium_breakout",
        "name": "Premium breakout: buy the option that moves first",
        "category": "options",
        "description": (
            "Each day the next-week ATM call and put are noted at 09:45. The first one whose "
            "premium closes a bar 10 points above its 09:45 price is bought at the next bar's "
            "open; one trade a day, out at 15:15. The entry and exit rules below never fire and "
            "are not used. Backtest only. Run it on the index (NIFTY 50), not on a contract."
        ),
        "dsl_json": {
            "dsl_schema_version": "1.8",
            "meta": {
                "name": "Premium breakout",
                "description": "Buy the call or the put, whichever premium rises first.",
            },
            "context": {
                "timeframe": "5m",
                "session_filter": {"start": "09:15", "end": "14:30"},
                "exit_time": "15:15",
            },
            "indicators": [],
            "entry": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {"type": "compare", "left": "close", "op": "<", "right": {"const": "0"}}
                ],
            },
            "exit": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {"type": "compare", "left": "close", "op": "<", "right": {"const": "0"}}
                ],
            },
            "premium_breakout": {
                "reference_time": "09:45",
                "rise": {"method": "points", "value": "10"},
                "strike_offset": 0,
                "expiry": "NEXT_WEEK",
                "sides": "both",
            },
            "risk": {
                "position_sizing": {"method": "percent_capital", "value": "25"},
                "stop_loss": {"method": "percent", "value": "30"},
                "target": {"method": "percent", "value": "60"},
                "trailing_stop": {"enabled": False},
            },
        },
    },
]


def list_templates() -> list[dict[str, Any]]:
    return copy.deepcopy(TEMPLATES)
