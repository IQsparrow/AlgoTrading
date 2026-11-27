"""Backtest metrics (M5). Formulas are defined in docs/18_ANALYTICS_DEFINITIONS.md. Pure: no
database access.

All money and ratios are Decimal. Money is rounded to paise; ratios to 6 dp. A ratio whose
denominator is zero is reported as None (JSON null), never as 0 or infinity.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from app.core.money import money


class TradeLike(Protocol):
    @property
    def gross_pnl(self) -> Decimal: ...
    @property
    def costs(self) -> Decimal: ...
    @property
    def net_pnl(self) -> Decimal: ...


class ResultLike(Protocol):
    """What the metrics read from a simulation, Indian or Forex."""

    bars_in_position: int
    turnover: Decimal

    @property
    def trades(self) -> Sequence[TradeLike]: ...
    @property
    def equity(self) -> Sequence[tuple[datetime, Decimal]]: ...
    @property
    def final_equity(self) -> Decimal: ...

RATIO_QUANT = Decimal("0.000001")
SECONDS_PER_YEAR = Decimal("31557600")  # 365.25 days
SESSION_MINUTES = Decimal("375")  # NSE regular session 09:15-15:30 IST
TRADING_DAYS_PER_YEAR = Decimal("250")


def _ratio(value: Decimal | None) -> Decimal | None:
    return None if value is None else value.quantize(RATIO_QUANT)


def _max_drawdown(values: list[Decimal]) -> Decimal:
    peak = values[0]
    worst = Decimal("0")
    for value in values:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


def _sharpe_like(
    values: list[Decimal], interval_seconds: int, bars_per_year: Decimal | None = None
) -> Decimal | None:
    returns = [
        (cur - prev) / prev for prev, cur in zip(values, values[1:], strict=False) if prev > 0
    ]
    if len(returns) < 2:
        return None
    mean = sum(returns, Decimal("0")) / len(returns)
    variance = sum(((r - mean) ** 2 for r in returns), Decimal("0")) / (len(returns) - 1)
    if variance <= 0:
        return None
    if bars_per_year is None:
        bars_per_day = SESSION_MINUTES * 60 / Decimal(interval_seconds)
        bars_per_year = bars_per_day * TRADING_DAYS_PER_YEAR
    return mean / variance.sqrt() * bars_per_year.sqrt()


def compute_metrics(
    result: ResultLike,
    initial_capital: Decimal,
    interval_seconds: int,
    bars_per_year: Decimal | None = None,
) -> dict[str, object]:
    """`bars_per_year` overrides the NSE session length when annualising (Forex trades 24 hours)."""
    trades = result.trades
    count = len(trades)
    values = [value for _, value in result.equity]
    final = result.final_equity
    gross = sum((t.gross_pnl for t in trades), Decimal("0"))
    costs = sum((t.costs for t in trades), Decimal("0"))
    net = sum((t.net_pnl for t in trades), Decimal("0"))

    net_return = (final - initial_capital) / initial_capital
    span = result.equity[-1][0] - result.equity[0][0]
    span_seconds = Decimal(
        span.days * 86400 + span.seconds
    )  # whole seconds; sub-second part is irrelevant here
    years = span_seconds / SECONDS_PER_YEAR
    cagr: Decimal | None = None
    if years > 0 and final > 0:
        cagr = (final / initial_capital) ** (Decimal("1") / years) - 1

    wins = [t.net_pnl for t in trades if t.net_pnl > 0]
    losses = [t.net_pnl for t in trades if t.net_pnl < 0]
    gross_profit = sum(wins, Decimal("0"))
    gross_loss = -sum(losses, Decimal("0"))
    avg_win = gross_profit / len(wins) if wins else None
    avg_loss = sum(losses, Decimal("0")) / len(losses) if losses else None
    payoff = avg_win / -avg_loss if avg_win is not None and avg_loss is not None else None

    return {
        "initial_capital": money(initial_capital),
        "final_equity": money(final),
        "net_pnl": money(net),
        "gross_pnl": money(gross),
        "total_costs": money(costs),
        "net_return": _ratio(net_return),
        "cagr": _ratio(cagr),
        "max_drawdown": _ratio(_max_drawdown(values)),
        "number_of_trades": count,
        "win_rate": _ratio(Decimal(len(wins)) / count) if count else None,
        "profit_factor": _ratio(gross_profit / gross_loss) if gross_loss > 0 else None,
        "expectancy": money(net / count) if count else None,
        "avg_win": money(avg_win) if avg_win is not None else None,
        "avg_loss": money(avg_loss) if avg_loss is not None else None,
        "payoff_ratio": _ratio(payoff),
        "exposure": _ratio(Decimal(result.bars_in_position) / len(result.equity)),
        "turnover": _ratio(result.turnover / initial_capital),
        "sharpe_like": _ratio(_sharpe_like(values, interval_seconds, bars_per_year)),
    }
