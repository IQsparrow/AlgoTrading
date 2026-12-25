"""Trendline Breaker on stored broker bars: the chart overlay and the report (docs/29 section 14).

The model itself is `app.strategies.trendline_breaker`. This module only feeds it the stored
`fx_mt5` bars and shapes what comes out. MT5 bars are BID prices, stored as mid = bid + spread / 2;
the model runs on bid prices again (mid - spread / 2), the prices a broker chart shows, so that its
lines match a chart of the same broker feed.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.time import as_utc
from app.db.models import Candle, Mt5Connection, Mt5Symbol
from app.mt5 import clean, history
from app.strategies.dsl import SignalModel
from app.strategies.trendline_breaker import (
    DIRECTIONS,
    BarOutput,
    Event,
    TlbBar,
    TlbParams,
    TlbResult,
    run,
)

OVERLAY_BARS = 1500
OVERLAY_BARS_MAX = 20_000  # every bar a chart has loaded, oldest to newest
REPORT_BARS_MAX = 150_000
WARMUP_BARS = 500
TRADE_ROWS = 300
ZERO = Decimal(0)
SIX = Decimal("0.000001")


def params_from(raw: dict[str, Any]) -> TlbParams:
    """Parameters from query strings or a stored document, checked."""
    try:
        params = TlbParams(
            swing_length=int(raw.get("swing_length", 5)),
            retest_bars=int(raw.get("retest_bars", 20)),
            direction=str(raw.get("direction", "both")),
            stop_buffer_ticks=int(raw.get("stop_buffer_ticks", 0)),
            risk_reward=Decimal(str(raw.get("risk_reward", "2"))),
            max_bars_in_trade=int(raw.get("max_bars_in_trade", 0)),
        )
        params.check()
    except (ValueError, ArithmeticError) as exc:
        raise ValidationError(f"trendline breaker parameters: {exc}") from None
    return params


def params_of(model: SignalModel) -> TlbParams:
    return TlbParams(
        model.swing_length,
        model.retest_bars,
        model.direction,
        model.stop_buffer_ticks,
        model.risk_reward,
        model.max_bars_in_trade,
    )


def tick_of(sym: Mt5Symbol) -> Decimal:
    return sym.tick_size if sym.tick_size > ZERO else sym.point


def bid_bars(candles: list[Candle]) -> tuple[list[TlbBar], list[Decimal]]:
    """Stored mid bars turned back into bid bars, and each bar's spread in price units."""
    bars: list[TlbBar] = []
    spreads: list[Decimal] = []
    for c in candles:
        half = (c.spread or ZERO) / 2
        bars.append(
            TlbBar(
                int(as_utc(c.ts_utc).timestamp()),
                (c.open - half).quantize(SIX, ROUND_HALF_UP),
                (c.high - half).quantize(SIX, ROUND_HALF_UP),
                (c.low - half).quantize(SIX, ROUND_HALF_UP),
                (c.close - half).quantize(SIX, ROUND_HALF_UP),
            )
        )
        spreads.append(c.spread or ZERO)
    return bars, spreads


def iso(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def _price(value: Decimal | None, digits: int = 8) -> str | None:
    """A price as text, rounded to the symbol's digits (a line price has many decimals)."""
    if value is None:
        return None
    return clean.show(value.quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP))


MARKER_OF = {
    ("entry", "long"): "B",
    ("entry", "short"): "S",
    ("tp", "long"): "TP",
    ("tp", "short"): "TP",
    ("sl", "long"): "SL",
    ("sl", "short"): "SL",
    ("rejected", "long"): "X",
    ("rejected", "short"): "X",
    ("time_exit", "long"): "CLOSE",
    ("time_exit", "short"): "CLOSE",
}


def event_public(e: Event, digits: int) -> dict[str, Any]:
    return {
        "time": iso(e.time),
        "epoch": e.time,
        "kind": e.kind,
        "side": e.side,
        "price": _price(e.price, digits),
        "stop": _price(e.stop, digits),
        "target": _price(e.target, digits),
        "reason": e.reason,
        "marker": MARKER_OF.get((e.kind, e.side)),
    }


def _line_public(out: BarOutput | None, side: str, digits: int) -> dict[str, Any] | None:
    if out is None:
        return None
    view = out.resistance if side == "long" else out.support
    return {
        "state": view.state,
        "price": _price(view.price, digits),
        "stop": _price(view.stop, digits),
    }


def plain_bars(candles: list[Candle]) -> list[TlbBar]:
    """Stored bars as they are (no spread): Indian instruments and any series without a bid."""
    return [
        TlbBar(int(as_utc(c.ts_utc).timestamp()), c.open, c.high, c.low, c.close) for c in candles
    ]


def overlay_doc(
    series: list[TlbBar],
    tick: Decimal,
    digits: int,
    params: TlbParams,
    *,
    symbol: str,
    timeframe: str,
    price: str,
    start: datetime | None = None,
) -> dict[str, Any]:
    """The chart document of one model run. The model always runs over every bar given; `start`
    only leaves out lines that ended, and markers and events that happened, before it. Shared by
    the MT5 chart and the Indian chart: one implementation (signal-model recipe, step 7)."""
    result = run(series, tick, params)
    first = None if start is None else int(as_utc(start).timestamp())
    events = [event_public(e, digits) for e in result.events() if first is None or e.time >= first]
    last = result.bars[-1] if result.bars else None
    return {
        "model": "trendline_breaker",
        "symbol": symbol,
        "timeframe": timeframe,
        "price": price,
        "params": params_public(params),
        "bars": len(series),
        "first": None if not series else iso(series[0].time),
        "last": None if not series else iso(series[-1].time),
        "from": None if first is None else iso(first),
        "hash": result.digest(),
        "segments": [
            {
                "side": s.side,
                "from": iso(s.t1),
                "from_epoch": s.t1,
                "from_price": _price(s.p1, digits),
                "to": iso(s.end_time),
                "to_epoch": s.end_time,
                "to_price": _price(s.end_price, digits),
                "broken": s.broken,
                "dashed": s.broken or s.ended in ("dropped", "used"),
                "ended": s.ended,
            }
            for s in result.segments
            if first is None or s.end_time >= first
        ],
        "markers": [e for e in events if e["marker"] is not None],
        "events": events[-200:],
        "now": {
            "resistance": _line_public(last, "long", digits),
            "support": _line_public(last, "short", digits),
        },
    }


def overlay(
    db: Session,
    row: Mt5Connection,
    sym: Mt5Symbol,
    *,
    timeframe: str,
    params: TlbParams,
    end: datetime | None,
    bars: int,
    start: datetime | None = None,
) -> dict[str, Any]:
    """Lines and markers over the latest `bars` closed bars up to `end`. Nothing after `end` is
    read, so a replay that stops at a bar shows exactly what a full run showed there."""
    if not 1 <= bars <= OVERLAY_BARS_MAX:
        raise ValidationError(f"bars must be from 1 to {OVERLAY_BARS_MAX}")
    check_range(start, end)
    candles = history.candle_rows(
        db, row, symbol=sym, timeframe=timeframe, start=None, end=end, limit=bars
    )
    series, _spreads = bid_bars(candles)
    return overlay_doc(
        series,
        tick_of(sym),
        sym.digits,
        params,
        symbol=sym.name,
        timeframe=timeframe,
        price="bid",
        start=start,
    )


def check_range(start: datetime | None, end: datetime | None) -> None:
    if start is not None and end is not None and as_utc(start) >= as_utc(end):
        raise ValidationError("from must be earlier than to")


def params_public(p: TlbParams) -> dict[str, Any]:
    return {
        "swing_length": p.swing_length,
        "retest_bars": p.retest_bars,
        "direction": p.direction,
        "stop_buffer_ticks": p.stop_buffer_ticks,
        "risk_reward": clean.show(p.risk_reward),
        "max_bars_in_trade": p.max_bars_in_trade,
    }


# ------------------------------------------------------------------ the report


@dataclass(frozen=True)
class SimTrade:
    side: Literal["long", "short"]
    signal_time: int
    entry_time: int
    entry: Decimal
    line: Decimal  # the line price when the order was made or filled
    stop: Decimal
    target: Decimal
    exit_time: int | None
    exit_price: Decimal | None
    reason: str  # tp | sl | time_exit | open

    @property
    def move(self) -> Decimal | None:
        if self.exit_price is None:
            return None
        return self.exit_price - self.entry if self.side == "long" else self.entry - self.exit_price


def _target(
    side: str, fill: Decimal, stop: Decimal, line_target: Decimal, rr: Decimal, basis: str
) -> Decimal:
    if basis == "line":
        return line_target
    distance = abs(fill - stop) * rr
    return fill + distance if side == "long" else fill - distance


def _follow(
    side: str,
    index: int,
    series: list[TlbBar],
    spreads: list[Decimal],
    entry: Decimal,
    stop: Decimal,
    target: Decimal,
    max_bars: int,
    *,
    first: int,
    fill_bar: bool,
) -> tuple[int | None, Decimal | None, str]:
    """Walk the bars from `first`: a long's stop and target are tested on the bid, a short's on the
    ask (bid + the bar's spread). The stop comes before the target when one bar holds both. On the
    bar a limit order filled, the target counts only if that bar closed beyond it (the bar's high
    may have come before the fill)."""
    for j in range(first, len(series)):
        bar, spread = series[j], spreads[j]
        if max_bars > 0 and j - index >= max_bars and not (fill_bar and j == first):
            price = bar.open if side == "long" else bar.open + spread
            return series[j].time, price, "time_exit"
        if side == "long":
            if bar.low <= stop:
                return bar.time, stop, "sl"
            reached = bar.close >= target if (fill_bar and j == first) else bar.high >= target
            if reached:
                return bar.time, target, "tp"
        else:
            if bar.high + spread >= stop:
                return bar.time, stop, "sl"
            reached = (
                bar.close + spread <= target
                if (fill_bar and j == first)
                else bar.low + spread <= target
            )
            if reached:
                return bar.time, target, "tp"
    return None, None, "open"


def simulate_close(
    result: TlbResult,
    series: list[TlbBar],
    spreads: list[Decimal],
    *,
    basis: str,
    max_chase: Decimal | None,
    from_epoch: int,
) -> list[SimTrade]:
    """entry_mode "close": a market order when the retest bar closes, a buy at the ask and a sell
    at the bid of that close (the bar's spread), one open trade per side."""
    trades: list[SimTrade] = []
    index_of = {b.time: i for i, b in enumerate(series)}
    free_after = {"long": -1, "short": -1}
    for out in result.bars:
        for e in out.events:
            if e.kind != "entry" or e.time < from_epoch or out.index <= free_after[e.side]:
                continue
            assert e.price is not None and e.stop is not None and e.target is not None
            bar, spread = series[out.index], spreads[out.index]
            fill = bar.close + spread if e.side == "long" else bar.close
            stop_distance = abs(fill - e.stop)
            if (e.stop >= fill) if e.side == "long" else (e.stop <= fill):
                continue  # the stop is on the wrong side of the price: the order would be refused
            if max_chase is not None and abs(fill - e.price) > max_chase * stop_distance:
                continue
            target = _target(e.side, fill, e.stop, e.target, result.params.risk_reward, basis)
            t_time, t_price, why = _follow(
                e.side,
                out.index,
                series,
                spreads,
                fill,
                e.stop,
                target,
                result.params.max_bars_in_trade,
                first=out.index + 1,
                fill_bar=False,
            )
            trades.append(
                SimTrade(
                    e.side, e.time, e.time, fill, e.price, e.stop, target, t_time, t_price, why
                )
            )
            free_after[e.side] = len(series) if t_time is None else index_of[t_time]
    return trades


def simulate_limit(
    result: TlbResult,
    series: list[TlbBar],
    spreads: list[Decimal],
    *,
    basis: str,
    from_epoch: int,
) -> list[SimTrade]:
    """entry_mode "limit_at_line": after a break a limit order rests at the line, moved to the
    line's price at each bar. It fills only when the price trades THROUGH the line (a buy when the
    ask goes below it, a sell when the bid goes above it), at the line or at the open if the bar
    opened through it. It is cancelled when the line is dropped, replaced or used, or the window
    ends. A retest bar that reaches the stop is a fill followed by a stop-out, not a rejection."""
    trades: list[SimTrade] = []
    index_of = {b.time: i for i, b in enumerate(series)}
    rr = result.params.risk_reward
    for side in ("long", "short"):
        pending: Any = None  # (line, stop, break_index)
        busy_until = -1
        for out in result.bars:
            i = out.index
            view = out.resistance if side == "long" else out.support
            mine = [e for e in out.events if e.side == side]
            if pending is not None and view.line is not None and view.line != pending[0]:
                pending = None  # the line was replaced at the start of this bar
            if pending is not None and i > busy_until:
                line, stop, broke_at = pending
                window_over = any(
                    e.kind == "dropped" and e.reason == "the retest window passed" for e in mine
                )
                if not window_over and i > broke_at:
                    bar, spread = series[i], spreads[i]
                    price = line.price_at(bar.time)
                    if side == "long":
                        through = bar.low + spread < price
                        fill = min(price, bar.open + spread)
                    else:
                        through = bar.high > price
                        fill = max(price, bar.open)
                    if through and bar.time >= from_epoch:
                        valid = (stop < fill) if side == "long" else (stop > fill)
                        if valid:
                            risk = abs(price - stop)
                            line_target = price + rr * risk if side == "long" else price - rr * risk
                            target = _target(side, fill, stop, line_target, rr, basis)
                            stopped = (
                                (bar.low <= stop) if side == "long" else (bar.high + spread >= stop)
                            )
                            if stopped:
                                trades.append(
                                    SimTrade(
                                        side,
                                        bar.time,
                                        bar.time,
                                        fill,
                                        price,
                                        stop,
                                        target,
                                        bar.time,
                                        stop,
                                        "sl",
                                    )
                                )
                                busy_until = i
                            else:
                                t_time, t_price, why = _follow(
                                    side,
                                    i,
                                    series,
                                    spreads,
                                    fill,
                                    stop,
                                    target,
                                    result.params.max_bars_in_trade,
                                    first=i,
                                    fill_bar=True,
                                )
                                trades.append(
                                    SimTrade(
                                        side,
                                        bar.time,
                                        bar.time,
                                        fill,
                                        price,
                                        stop,
                                        target,
                                        t_time,
                                        t_price,
                                        why,
                                    )
                                )
                                busy_until = len(series) if t_time is None else index_of[t_time]
                    if through:
                        pending = None
                    elif any(e.kind in ("dropped", "rejected") for e in mine) or view.line is None:
                        pending = None
                else:
                    pending = None
            for e in mine:
                if e.kind == "break" and view.line is not None:
                    pending = (view.line, e.stop, i)
    return sorted(trades, key=lambda t: t.entry_time)


def indicator_trades(result: TlbResult, from_epoch: int) -> list[SimTrade]:
    """(a) the model's own trades: filled at the line price, no spread, no costs."""
    out: list[SimTrade] = []
    for t in result.trades:
        if t.entry_time < from_epoch:
            continue
        out.append(
            SimTrade(
                t.side,
                t.entry_time,
                t.entry_time,
                t.entry,
                t.entry,
                t.stop,
                t.target,
                t.exit_time,
                t.exit_price,
                t.exit_reason or "open",
            )
        )
    return out


def stats(
    trades: list[SimTrade], sym: Mt5Symbol, lots: Decimal, commission_per_lot: Decimal
) -> dict[str, Any]:
    """Results in points (price move / point) and in account currency for `lots`, using the
    symbol's tick value; a trade still open at the end of the range is not counted."""
    tick = tick_of(sym)
    closed = [t for t in trades if t.move is not None]
    rows: list[dict[str, Any]] = []
    points_all: list[Decimal] = []
    money_all: list[Decimal] = []
    run_len = longest = 0
    for t in closed:
        assert t.move is not None
        points = t.move / sym.point
        money = t.move / tick * sym.tick_value * lots - commission_per_lot * lots
        points_all.append(points)
        money_all.append(money)
        run_len = run_len + 1 if money < ZERO else 0
        longest = max(longest, run_len)
        rows.append(
            {
                "side": t.side,
                "entry_time": iso(t.entry_time),
                "entry": _price(t.entry, sym.digits),
                "line": _price(t.line, sym.digits),
                "difference": _price(abs(t.entry - t.line), sym.digits),
                "stop": _price(t.stop, sym.digits),
                "target": _price(t.target, sym.digits),
                "exit_time": None if t.exit_time is None else iso(t.exit_time),
                "exit": _price(t.exit_price, sym.digits),
                "reason": t.reason,
                "points": format(points.quantize(Decimal("0.1"), ROUND_HALF_UP), "f"),
                "money": format(money.quantize(Decimal("0.01"), ROUND_HALF_UP), "f"),
            }
        )
    wins = sum(1 for m in money_all if m > ZERO)
    count = len(closed)

    def q(value: Decimal, places: str) -> str:
        return format(value.quantize(Decimal(places), ROUND_HALF_UP), "f")

    total_points, total_money = sum(points_all, ZERO), sum(money_all, ZERO)
    digest = hashlib.sha256(
        json.dumps(
            [[r["side"], r["entry_time"], r["entry"], r["exit"], r["reason"]] for r in rows]
        ).encode()
    ).hexdigest()
    return {
        "trades": count,
        "open_trades": len(trades) - count,
        "wins": wins,
        "win_rate": None if count == 0 else q(Decimal(wins) * 100 / count, "0.1"),
        "total_points": q(total_points, "0.1"),
        "average_points": None if count == 0 else q(total_points / count, "0.1"),
        "total_money": q(total_money, "0.01"),
        "average_money": None if count == 0 else q(total_money / count, "0.01"),
        "largest_loss_money": q(min([m for m in money_all if m < ZERO], default=ZERO), "0.01"),
        "largest_loss_points": q(min([p for p in points_all if p < ZERO], default=ZERO), "0.1"),
        "longest_losing_run": longest,
        "hash": digest,
        "rows": rows[-TRADE_ROWS:],
        "rows_total": len(rows),
    }


def report(
    db: Session,
    row: Mt5Connection,
    sym: Mt5Symbol,
    *,
    timeframe: str,
    start: datetime,
    end: datetime,
    params: TlbParams,
    basis: str,
    max_chase: Decimal | None,
    lots: Decimal,
    commission_per_lot: Decimal,
) -> dict[str, Any]:
    """Run the model over stored bars from `start` to `end` and show the trades three ways."""
    if basis not in ("fill", "line"):
        raise ValidationError("target_basis must be fill or line")
    if params.direction not in DIRECTIONS:
        raise ValidationError("direction must be both, long or short")
    start, end = as_utc(start), as_utc(end)
    if start >= end:
        raise ValidationError("from must be earlier than to")
    if not ZERO < lots <= 100:
        raise ValidationError("lots must be more than 0 and at most 100")
    if commission_per_lot < ZERO:
        raise ValidationError("commission must not be negative")
    seconds = history.TIMEFRAMES[timeframe][1]
    if (end - start).total_seconds() / seconds > REPORT_BARS_MAX - WARMUP_BARS:
        raise ValidationError(
            f"a report covers at most {REPORT_BARS_MAX - WARMUP_BARS} bars; pick a shorter range"
        )
    warm = history.candle_rows(
        db,
        row,
        symbol=sym,
        timeframe=timeframe,
        start=None,
        end=start,
        limit=WARMUP_BARS,
    )
    main = history.candle_rows(
        db, row, symbol=sym, timeframe=timeframe, start=start, end=end, limit=REPORT_BARS_MAX
    )
    candles = [c for c in warm if as_utc(c.ts_utc) < start] + main
    series, spreads = bid_bars(candles)
    from_epoch = int(start.timestamp())
    base = {
        "model": "trendline_breaker",
        "symbol": sym.name,
        "timeframe": timeframe,
        "from": start.isoformat(),
        "to": end.isoformat(),
        "params": params_public(params),
        "entry": {
            "target_basis": basis,
            "max_chase": None if max_chase is None else clean.show(max_chase),
        },
        "lots": clean.show(lots),
        "commission_per_lot": clean.show(commission_per_lot),
        "bars": len([c for c in main]),
        "bars_with_warmup": len(series),
        "first_bar": None if not main else as_utc(main[0].ts_utc).isoformat(),
        "last_bar": None if not main else as_utc(main[-1].ts_utc).isoformat(),
        "spread_missing": any(c.spread is None for c in candles),
        "point": clean.show(sym.point),
        "tick_value": clean.show(sym.tick_value),
        "currency": sym.currency_profit,
    }
    if not main:
        return {**base, "sets": None, "note": "no stored bars in this range; load history first"}
    result = run(series, tick_of(sym), params)
    sets = {
        "indicator": stats(indicator_trades(result, from_epoch), sym, lots, ZERO),
        "close": stats(
            simulate_close(
                result, series, spreads, basis=basis, max_chase=max_chase, from_epoch=from_epoch
            ),
            sym,
            lots,
            commission_per_lot,
        ),
        "limit": stats(
            simulate_limit(result, series, spreads, basis=basis, from_epoch=from_epoch),
            sym,
            lots,
            commission_per_lot,
        ),
    }
    digest = hashlib.sha256(
        json.dumps(
            [
                result.digest(),
                basis,
                str(max_chase),
                str(lots),
                str(commission_per_lot),
                [sets[k]["hash"] for k in sets],
            ]
        ).encode()
    ).hexdigest()
    return {**base, "model_hash": result.digest(), "hash": digest, "sets": sets}
