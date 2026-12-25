"""What a strategy says at the end of a bar, for the paper desk: the same for a live run and a
backtest. Only finished bars and proven figures count, as in `rules`."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.backtest.simulator import atr_indicator_id, time_exit_due
from app.data.timeframes import INTERVAL_SECONDS
from app.orderflow import history, rules, summary
from app.orderflow.collector import Collector
from app.orderflow.flow import SECOND
from app.orderflow.marks import Mark
from app.orderflow.paper import Decision, Features, Quote
from app.orderflow.profile import Minutes, Part, join
from app.orderflow.types import InstrumentSpec
from app.orderflow.walls import WallEvent
from app.strategies.dsl import StrategyDSL

# Of the market's figures, those worth keeping beside the strategy's own rules.
KEPT = (
    "price_close",
    "delta",
    "delta_percent",
    "cvd_5",
    "volume_rank",
    "imbalance_buy",
    "imbalance_sell",
    "book_10",
    "spread",
    "wall_buy",
    "wall_sell",
    "vwap_day",
    "poc_day",
    "area_day",
    "data_trades",
    "data_book",
)


def length_of(dsl: StrategyDSL) -> int:
    return INTERVAL_SECONDS[dsl.context.timeframe] * SECOND


def since(dsl: StrategyDSL, end_ms: int) -> int:
    """From when trades are needed to check the bar that ends then."""
    first = end_ms - length_of(dsl)
    around = summary.document(dsl.context.timeframe)
    return min(rules.span(dsl, first, end_ms), rules.span(around, first, end_ms))


def decide(dsl: StrategyDSL, facts: rules.Facts, end_ms: int, holding: bool) -> Decision:
    """`holding`: a position is open, so the figures are kept for its exit."""
    due = time_exit_due(dsl, datetime.fromtimestamp(end_ms / 1000, tz=UTC))
    found = rules.evaluate(dsl, facts, end_ms - length_of(dsl), end_ms)
    if not found.results or found.results[-1].end_ms != end_ms:
        return Decision(end_ms, time_exit=due)
    last = found.results[-1]
    atr_id = atr_indicator_id(dsl)
    entry = last.long_entry or bool(last.short_entry)
    return Decision(
        end_ms=end_ms,
        long_entry=last.long_entry,
        long_exit=last.long_exit,
        short_entry=bool(last.short_entry),
        short_exit=bool(last.short_exit),
        time_exit=due,
        atr=None if atr_id is None else found.indicator(atr_id),
        features=_features(dsl, facts, found, end_ms) if entry or holding else [],
    )


def _features(
    dsl: StrategyDSL, facts: rules.Facts, found: rules.Evaluation, end_ms: int
) -> Features:
    rows = summary.strategy_facts(dsl, found)
    # When rules came to hold needs more than the one bar that is checked here.
    kept: list[dict[str, Any]] = [asdict(f) for f in rows if not f.id.endswith("_times")]
    try:
        around = summary.build(facts, dsl.context.timeframe, end_ms)
    except summary.NotReadable as exc:
        return [*kept, asdict(summary.Fact("market", "Market", "Market figures", None, str(exc)))]
    return kept + [asdict(f) for f in around if f.id in KEPT]


@dataclass(frozen=True)
class Moment:
    """What the check of a bar rests on, taken from the feed at the moment the bar was over. The
    check itself can then run elsewhere, and nothing that arrives meanwhile can change it."""

    spec: InstrumentSpec
    end_ms: int
    since_ms: int
    memory: list[Part]
    stored_until_ms: int | None  # the stored minutes are needed up to here; None: not at all
    open_end: bool
    marks: dict[int, Mark]
    events: list[WallEvent]
    holding: bool

    @classmethod
    def of(cls, source: Collector, dsl: StrategyDSL, end_ms: int, holding: bool) -> Moment:
        assert source.instrument is not None
        start = since(dsl, end_ms)
        memory, until = history.held(source, start, end_ms)
        marks, events = rules.book_facts(source)
        down = source.flow.down
        return cls(
            source.instrument, end_ms, start, memory, until, not down, marks, events, holding
        )

    def decide(self, dsl: StrategyDSL, db: Session) -> Decision:
        earlier: list[Part] = []
        if self.stored_until_ms is not None:
            spec, until = self.spec, self.stored_until_ms
            earlier, _ = history.parts(db, spec.instrument_id, spec, self.since_ms, until)
        minutes = Minutes(join(earlier, self.memory), open_end=self.open_end)
        facts = rules.Facts(self.spec, minutes, self.marks, self.events)
        return decide(dsl, facts, self.end_ms, self.holding)


def quote_of(source: Collector, at_ms: int) -> Quote | None:
    """The proven book as the desk reads it. None while one side is empty or it is crossed."""
    book = source.builder.book
    bid, ask = book.best_bid, book.best_ask
    if bid is None or ask is None or bid >= ask:
        return None
    return Quote(at_ms, bid, ask, lambda: book.top(100))
