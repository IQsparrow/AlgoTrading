"""Reconciliation for paper accounts (M6, D48). Pure: no database access.

Rebuilds positions and cash from executions and the cash ledger, then compares them with the stored
`positions` table and the final ledger balance. Mismatches are reported, never silently corrected.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

ZERO = Decimal("0")
BUY = "BUY"
SELL = "SELL"


@dataclass(frozen=True)
class ExecRow:
    seq: int
    instrument_id: str
    side: str
    qty: int
    price: Decimal
    fee: Decimal
    margin: Decimal = ZERO
    cash_model: str = "notional"


@dataclass(frozen=True)
class LedgerRow:
    seq: int
    entry_type: str
    amount: Decimal
    balance_after: Decimal


@dataclass(frozen=True)
class PositionRow:
    instrument_id: str
    net_qty: int
    avg_price: Decimal
    realized_pnl: Decimal


@dataclass
class _Rebuilt:
    net_qty: int = 0
    avg_price: Decimal = ZERO
    basis: Decimal = ZERO
    realized: Decimal = ZERO


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail}


def rebuild_positions(execs: Sequence[ExecRow]) -> tuple[dict[str, _Rebuilt], list[str]]:
    """Replay executions in order. Returns the rebuilt positions and any structural issues."""
    issues: list[str] = []
    out: dict[str, _Rebuilt] = {}
    for e in sorted(execs, key=lambda x: x.seq):
        p = out.setdefault(e.instrument_id, _Rebuilt())
        if e.side == BUY and p.net_qty >= 0:
            if p.net_qty != 0:
                issues.append(
                    f"{e.instrument_id}: buy while a position is open (scaling in is not supported)"
                )
            p.net_qty += e.qty
            p.basis += e.qty * e.price + e.fee
            p.avg_price = e.price
        elif e.side == SELL and p.net_qty > 0:
            if e.qty != p.net_qty:
                issues.append(
                    f"{e.instrument_id}: sell of {e.qty} while holding {p.net_qty} "
                    "(exits must close the position)"
                )
            p.realized += e.qty * e.price - e.fee - p.basis
            p.net_qty -= e.qty
            if p.net_qty == 0:
                p.basis = ZERO
                p.avg_price = ZERO
        elif e.side == SELL and p.net_qty == 0:
            p.net_qty = -e.qty
            p.basis = e.qty * e.price - e.fee
            p.avg_price = e.price
        elif e.side == BUY and p.net_qty < 0:
            if e.qty != -p.net_qty:
                issues.append(
                    f"{e.instrument_id}: cover of {e.qty} while short {-p.net_qty} "
                    "(exits must close the position)"
                )
            p.realized += p.basis - (e.qty * e.price + e.fee)
            p.net_qty += e.qty
            if p.net_qty == 0:
                p.basis = ZERO
                p.avg_price = ZERO
        else:
            issues.append(f"unknown side {e.side!r} on execution {e.seq}")
    return out, issues


def expected_cash(capital: Decimal, execs: Sequence[ExecRow]) -> Decimal:
    """Notional rows use price × qty. Margin rows block and release margin, plus signed P&L on the
    close."""
    cash = capital
    open_margin: dict[str, tuple[int, Decimal, Decimal]] = {}
    for e in sorted(execs, key=lambda x: x.seq):
        if e.cash_model != "margin":
            if e.side == BUY:
                cash -= e.qty * e.price + e.fee
            elif e.side == SELL:
                cash += e.qty * e.price - e.fee
            continue
        held = open_margin.get(e.instrument_id)
        if held is None or held[0] == 0:
            signed = e.qty if e.side == BUY else -e.qty
            cash -= e.margin + e.fee
            open_margin[e.instrument_id] = (signed, e.price, e.margin)
            continue
        signed, entry, blocked = held
        qty = abs(signed)
        pnl = (e.price - entry) * qty if signed > 0 else (entry - e.price) * qty
        cash += blocked + pnl - e.fee
        open_margin[e.instrument_id] = (0, ZERO, ZERO)
    return cash


def ledger_issues(ledger: Sequence[LedgerRow]) -> list[str]:
    """Each row's balance_after must equal the running sum of amounts in seq order."""
    issues: list[str] = []
    running = ZERO
    for row in sorted(ledger, key=lambda r: r.seq):
        running += row.amount
        if running != row.balance_after:
            issues.append(
                f"ledger seq {row.seq}: balance {row.balance_after} but running sum is {running}"
            )
    return issues


def reconcile(
    execs: Sequence[ExecRow],
    ledger: Sequence[LedgerRow],
    positions: Sequence[PositionRow],
    capital: Decimal,
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    rebuilt, exec_issues = rebuild_positions(execs)
    checks.append(
        _check(
            "executions_consistent",
            not exec_issues,
            "; ".join(exec_issues) or "every exit closes the full position",
        )
    )

    chain = ledger_issues(ledger)
    checks.append(
        _check(
            "ledger_chain", not chain, "; ".join(chain) or "balances chain from the seed deposit"
        )
    )

    final_cash = max(ledger, key=lambda r: r.seq).balance_after if ledger else ZERO
    expected = expected_cash(capital, execs)
    checks.append(
        _check(
            "cash_matches_executions",
            final_cash == expected,
            f"ledger {final_cash}, executions {expected}",
        )
    )

    stored = {p.instrument_id: p for p in positions}
    rows: list[dict[str, Any]] = []
    mismatched: list[str] = []
    for iid in sorted(set(rebuilt) | set(stored)):
        r = rebuilt.get(iid, _Rebuilt())
        s = stored.get(iid)
        s_qty = s.net_qty if s else 0
        s_real = s.realized_pnl if s else ZERO
        s_avg = s.avg_price if s else ZERO
        ok = (
            r.net_qty == s_qty and r.realized == s_real and (r.net_qty == 0 or r.avg_price == s_avg)
        )
        if not ok:
            mismatched.append(iid)
        rows.append(
            {
                "instrument_id": iid,
                "rebuilt_qty": r.net_qty,
                "stored_qty": s_qty,
                "rebuilt_realized": str(r.realized),
                "stored_realized": str(s_real),
                "ok": ok,
            }
        )
    checks.append(
        _check(
            "positions_match_executions",
            not mismatched,
            "all positions match" if not mismatched else f"mismatch: {', '.join(mismatched)}",
        )
    )
    margin_net = sum(
        (r.amount for r in ledger if r.entry_type in ("MARGIN_BLOCK", "MARGIN_RELEASE")), ZERO
    )
    flat = all(r.net_qty == 0 for r in rebuilt.values())
    checks.append(
        _check(
            "margin_released_when_flat",
            (not flat) or margin_net == ZERO,
            "no residual margin"
            if margin_net == ZERO or not flat
            else f"margin still blocked {margin_net}",
        )
    )

    status = "OK" if all(c["ok"] for c in checks) else "MISMATCH"
    return {
        "status": status,
        "checks": checks,
        "positions": rows,
        "cash": {"ledger": str(final_cash), "expected": str(expected)},
    }
