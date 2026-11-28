"""Report and storage fields for runs that number their positions (D111, docs/28): partial exits
(several trade rows per position) and multi-leg options (one row per position, with its legs).

Everything here is ADDED to the existing report and to the stored trade's JSON. A run of a
document without these features gets none of it, so its `result_sha256` does not change.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from app.backtest.multileg import MARGIN_NOTE, MARGIN_RULE, NET_CREDIT, NET_DEBIT
from app.backtest.simulator import LegFill, TradeRecord
from app.core.money import money, price
from app.strategies.dsl import StrategyDSL

MODEL_LEVEL_TEST = (
    "Stop and target are tested on the net premium at underlying prices of each bar (open, high, "
    "low, close and any leg strike between low and high), the stop first. A level reached inside "
    "a bar fills every leg at its model premium at the underlying price where the net premium "
    "first reaches the level."
)
REAL_LEVEL_TEST = (
    "Stop and target are tested on the net premium at each bar's open and close only, the stop "
    "first. A touch inside a bar that is gone by the close is not seen."
)


def numbered(dsl: StrategyDSL) -> bool:
    return dsl.risk.partial_exits is not None or dsl.options is not None


def _leg_json(number: int, leg: LegFill) -> dict[str, Any]:
    return {
        "leg": number,
        "action": leg.action,
        "right": leg.contract.right,
        "strike": leg.contract.strike,
        "expiry": leg.contract.expiry.isoformat(),
        "symbol": leg.contract.symbol,
        "ratio": leg.ratio,
        "qty": leg.qty,
        "entry_price": price(leg.entry_price),
        "exit_price": price(leg.exit_price),
        "gross_pnl": money(leg.gross_pnl),
        "costs": money(leg.costs),
        "net_pnl": money(leg.net_pnl),
        "margin": money(leg.margin),
        "entry_costs": leg.entry_costs.to_json(),
        "exit_costs": leg.exit_costs.to_json(),
    }


def trade_extra(trade: TradeRecord) -> dict[str, Any]:
    """Fields added to one trade row. Empty for a run that does not number positions."""
    if trade.position <= 0:
        return {}
    extra: dict[str, Any] = {"position": trade.position}
    if trade.legs:
        extra["structure"] = NET_CREDIT if trade.side == "SHORT" else NET_DEBIT
        extra["legs"] = [_leg_json(i, leg) for i, leg in enumerate(trade.legs, start=1)]
    return extra


def _positions(trades: Sequence[TradeRecord]) -> list[dict[str, Any]]:
    """One line per position: which rows belong to it and what they add up to."""
    grouped: dict[int, list[tuple[int, TradeRecord]]] = {}
    for seq, trade in enumerate(trades, start=1):
        grouped.setdefault(trade.position, []).append((seq, trade))
    out: list[dict[str, Any]] = []
    for number in sorted(grouped):
        rows = grouped[number]
        last = rows[-1][1]
        out.append(
            {
                "position": number,
                "rows": [seq for seq, _ in rows],
                "qty": sum(t.qty for _, t in rows),
                "entry_ts": rows[0][1].entry_ts,
                "exit_ts": last.exit_ts,
                "exit_reason": last.exit_reason,
                "gross_pnl": money(sum((t.gross_pnl for _, t in rows), Decimal(0))),
                "costs": money(sum((t.costs for _, t in rows), Decimal(0))),
                "net_pnl": money(sum((t.net_pnl for _, t in rows), Decimal(0))),
            }
        )
    return out


def extend_report(
    report: dict[str, Any], dsl: StrategyDSL, trades: Sequence[TradeRecord], *, real_premiums: bool
) -> None:
    for row, trade in zip(report["trades"], trades, strict=True):
        row.update(trade_extra(trade))
    report["positions"] = _positions(trades)
    if dsl.options is not None:
        report["multi_leg"] = {
            "legs": [leg.model_dump(mode="json") for leg in dsl.options],
            "margin": {"rule": MARGIN_RULE, "note": MARGIN_NOTE},
            "level_test": REAL_LEVEL_TEST if real_premiums else MODEL_LEVEL_TEST,
        }
