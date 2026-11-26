"""Option fill rules (D83): buy at the ask, sell at the bid, from the last quote.

A fill is refused when the quote is too old, when one side is missing, or when the spread is wider
than max(2% of mid, 2 ticks). Nothing is estimated: a refused fill is never priced from a model.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.core.time import as_utc
from app.live.quotes import QuoteRules


@dataclass(frozen=True)
class FillQuote:
    bid: Decimal | None
    ask: Decimal | None
    quote_at: datetime | None


def option_fill_price(
    quote: FillQuote | None,
    side: str,
    fill_ts: datetime,
    rules: QuoteRules,
    tick: Decimal,
) -> tuple[Decimal | None, str | None]:
    """(price, None) when fillable, or (None, reason) when the fill must be refused."""
    if side not in ("BUY", "SELL"):
        raise ValueError("side must be BUY or SELL")
    if quote is None or quote.quote_at is None:
        return None, "no quote before this bar"
    age = (as_utc(fill_ts) - as_utc(quote.quote_at)).total_seconds()
    limit = rules.max_age(is_option=True)
    if age > limit:
        return None, f"quote is {age:.0f}s old; limit is {limit}s"
    if quote.bid is None or quote.ask is None:
        return None, "no two-sided quote before this bar"
    if not rules.spread_ok(quote.bid, quote.ask, tick):
        spread = quote.ask - quote.bid
        return None, f"spread {spread} is wider than the limit"
    return (quote.ask if side == "BUY" else quote.bid), None
