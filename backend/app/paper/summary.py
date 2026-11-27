"""Daily account summary (docs/20): trades, P&L, costs, drawdown, risk events and data gaps.

Closed trades are derived from the append-only executions, by pairing each closing fill with the
open position of its instrument. The totals match the engine's own books: the net of a trade is its
gross P&L less both legs' costs, booked on the exit day (D84), so the sum over all days equals
`Position.realized_pnl`.

Unrealized P&L is the open positions at their last mark, so it exists only for today. A past day's
mark cannot be rebuilt, and is left empty rather than guessed. Max drawdown is measured on the
day's closed-trade P&L in exit order (peak to trough, from zero); it does not see the open
position's moves between fills.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.money import money
from app.core.time import as_utc, to_ist
from app.data.aggregate import day_start_utc
from app.db.models import Account, Execution, Order, PaperDeployment, Position, RiskEvent
from app.paper.risk import RULE_DATA_GAP
from app.paper.service import _mark

ZERO = Decimal("0")
MODES = ("paper-live", "paper", "all")
MAX_GAP_ROWS = 20


@dataclass(frozen=True)
class ClosedTrade:
    instrument_id: str
    exit_ts: datetime
    gross: Decimal
    costs: Decimal  # both legs

    @property
    def net(self) -> Decimal:
        return self.gross - self.costs


@dataclass(frozen=True)
class DaySummary:
    account_id: str
    account_name: str
    day: date
    mode: str
    trades: int
    wins: int
    losses: int
    gross_pnl: Decimal
    costs: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal | None  # None for a past day
    open_positions: int
    max_drawdown: Decimal
    risk_events: list[dict[str, Any]]
    data_gaps: list[dict[str, str]]

    def to_json(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "account_name": self.account_name,
            "day": self.day.isoformat(),
            "mode": self.mode,
            "trades": self.trades,
            "wins": self.wins,
            "losses": self.losses,
            "gross_pnl": str(money(self.gross_pnl)),
            "costs": str(money(self.costs)),
            "realized_pnl": str(money(self.realized_pnl)),
            "unrealized_pnl": (
                None if self.unrealized_pnl is None else str(money(self.unrealized_pnl))
            ),
            "open_positions": self.open_positions,
            "max_drawdown": str(money(self.max_drawdown)),
            "risk_events": self.risk_events,
            "data_gaps": self.data_gaps,
        }


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """The IST day as a half-open UTC interval."""
    return day_start_utc(day), day_start_utc(day + timedelta(days=1))


def closed_trades(executions: list[Execution]) -> list[ClosedTrade]:
    """Pair closing fills with the open position, per instrument, in time order."""
    trades: list[ClosedTrade] = []
    book: dict[str, tuple[int, Decimal, Decimal]] = {}  # instrument -> (net qty, avg, open fee)
    for ex in executions:
        qty, avg, open_fee = book.get(ex.instrument_id, (0, ZERO, ZERO))
        signed = ex.qty if ex.side == "BUY" else -ex.qty
        if qty == 0 or (qty > 0) == (signed > 0):
            held = abs(qty)
            added = abs(signed)
            avg = (avg * held + ex.price * added) / (held + added)
            book[ex.instrument_id] = (qty + signed, avg, open_fee + ex.fee)
            continue
        closing = min(abs(signed), abs(qty))
        direction = 1 if qty > 0 else -1
        fee_share = open_fee * closing / abs(qty)
        exit_fee = ex.fee * closing / abs(signed)
        trades.append(
            ClosedTrade(
                ex.instrument_id,
                as_utc(ex.ts_utc),
                (ex.price - avg) * closing * direction,
                fee_share + exit_fee,
            )
        )
        left = qty + signed
        if left == 0:
            book[ex.instrument_id] = (0, ZERO, ZERO)
        elif (left > 0) == (qty > 0):  # partly closed: the rest keeps its basis
            book[ex.instrument_id] = (left, avg, open_fee - fee_share)
        else:  # the fill flipped the position: the excess opens the other way
            excess = abs(signed) - closing
            book[ex.instrument_id] = (left, ex.price, ex.fee * excess / abs(signed))
    return trades


def max_drawdown(pnls: list[Decimal]) -> Decimal:
    """Largest fall from the running peak of cumulative P&L, starting from zero. Never negative."""
    peak = cumulative = worst = ZERO
    for pnl in pnls:
        cumulative += pnl
        peak = max(peak, cumulative)
        worst = max(worst, peak - cumulative)
    return worst


def _executions(db: Session, account_id: str, mode: str) -> list[Execution]:
    query = select(Execution).where(Execution.account_id == account_id)
    if mode != "all":
        query = (
            query.join(Order, Order.id == Execution.order_id)
            .join(PaperDeployment, PaperDeployment.id == Order.deployment_id)
            .where(PaperDeployment.mode == mode)
        )
    return list(db.scalars(query.order_by(Execution.ts_utc, Execution.seq)).all())


def _mode_instruments(db: Session, account_id: str, mode: str) -> set[str] | None:
    """Instruments the account trades in this mode; None for every instrument."""
    if mode == "all":
        return None
    rows = db.scalars(
        select(PaperDeployment.instrument_id).where(
            PaperDeployment.account_id == account_id, PaperDeployment.mode == mode
        )
    )
    return set(rows)


def _unrealized(db: Session, account_id: str, mode: str) -> tuple[Decimal, int]:
    allowed = _mode_instruments(db, account_id, mode)
    total, count = ZERO, 0
    for pos in db.scalars(select(Position).where(Position.account_id == account_id)):
        if pos.net_qty == 0 or (allowed is not None and pos.instrument_id not in allowed):
            continue
        total += (_mark(db, pos) - pos.avg_price) * pos.net_qty
        count += 1
    return total, count


def summarize_account(
    db: Session, account: Account, day: date, mode: str, now: datetime
) -> DaySummary:
    start, end = day_bounds(day)
    trades = closed_trades(_executions(db, account.id, mode))
    todays = sorted((t for t in trades if start <= t.exit_ts < end), key=lambda t: t.exit_ts)
    events = db.scalars(
        select(RiskEvent)
        .where(
            RiskEvent.account_id == account.id,
            RiskEvent.ts_utc >= start,
            RiskEvent.ts_utc < end,
        )
        .order_by(RiskEvent.ts_utc)
    ).all()
    counts = Counter((e.rule, e.decision) for e in events if e.rule != RULE_DATA_GAP)
    gaps = [
        {"ts": as_utc(e.ts_utc).isoformat(), "reason": e.reason}
        for e in events
        if e.rule == RULE_DATA_GAP
    ][:MAX_GAP_ROWS]
    is_today = day == to_ist(now).date()
    unrealized, open_positions = _unrealized(db, account.id, mode) if is_today else (None, 0)
    return DaySummary(
        account_id=account.id,
        account_name=account.name,
        day=day,
        mode=mode,
        trades=len(todays),
        wins=sum(1 for t in todays if t.net > 0),
        losses=sum(1 for t in todays if t.net < 0),
        gross_pnl=sum((t.gross for t in todays), ZERO),
        costs=sum((t.costs for t in todays), ZERO),
        realized_pnl=sum((t.net for t in todays), ZERO),
        unrealized_pnl=unrealized,
        open_positions=open_positions,
        max_drawdown=max_drawdown([t.net for t in todays]),
        risk_events=[
            {"rule": rule, "decision": decision, "count": count}
            for (rule, decision), count in sorted(counts.items())
        ],
        data_gaps=gaps,
    )


def summarize_user(
    db: Session, user_id: str, day: date, mode: str, now: datetime
) -> list[DaySummary]:
    """One summary per account of the user that trades in the mode (every account for "all")."""
    accounts = db.scalars(
        select(Account).where(Account.user_id == user_id).order_by(Account.created_at)
    ).all()
    out: list[DaySummary] = []
    for account in accounts:
        if mode != "all" and not _mode_instruments(db, account.id, mode):
            continue
        out.append(summarize_account(db, account, day, mode, now))
    return out


def _signed(value: Decimal) -> str:
    return f"{money(value):+,.2f}"


def summary_text(day: date, mode: str, items: list[DaySummary]) -> str:
    """The plain-text body sent by the alert channels."""
    lines = [f"Daily summary {day.isoformat()} ({mode})"]
    for s in items:
        unrealized = "n/a" if s.unrealized_pnl is None else _signed(s.unrealized_pnl)
        events = ", ".join(f"{e['rule']} {e['count']}" for e in s.risk_events) or "none"
        lines.append(
            f"{s.account_name}: {s.trades} trades ({s.wins} won, {s.losses} lost); "
            f"realized {_signed(s.realized_pnl)} (gross {_signed(s.gross_pnl)}, "
            f"costs {money(s.costs):,.2f}); unrealized {unrealized}; "
            f"max drawdown {money(s.max_drawdown):,.2f}; {s.open_positions} open; "
            f"data gaps {len(s.data_gaps)}; risk events: {events}"
        )
    return "\n".join(lines)
