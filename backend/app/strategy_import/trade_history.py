"""Analyser `trade_history`: a CSV of a bot's past trades -> a rule HYPOTHESIS (D109, docs/26).

Nobody can see inside someone else's bot. This analyser describes what the trades show, reads
the risk settings from them where the evidence is clear, and tests a fixed library of entry
rules against the platform's own bars to see which lines up best with the bot's entries. The
result is a draft to backtest, never a claim about the bot's real logic. Deterministic; no AI.
Reads candles; writes nothing.
"""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from typing import Any, get_args

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import as_utc, to_ist
from app.data.aggregate import bucket_start
from app.data.timeframes import Timeframe
from app.db.models import Candle, Instrument
from app.fx.pairs import is_fx
from app.strategies.engine import Bar
from app.strategy_import import registry, rule_match
from app.strategy_import.contract import (
    AnalysisContext,
    ImporterDescriptor,
    ImportIssue,
    ImportResult,
    ImportSource,
    OptionSpec,
    checked,
    no_draft,
)
from app.strategy_import.rule_match import Candidate, Score
from app.strategy_import.trade_stats import (
    MIN_CLUSTER,
    MIN_TRADES,
    Trade,
    describe,
    infer_risk,
    parse_trades,
)

MIN_TRADES_FOR_MEDIUM = 30  # per side, for a confidence above "low"
MAX_BARS = 50_000  # bars between the first entry and the last exit
TOP_CANDIDATES = 5
MAX_LISTED_ROWS = 20
EXIT_RULE_RECALL = Decimal("0.6")
DEFAULT_STOP_PCT = "1"
DEFAULT_SIZE_PCT = "10"
_NEVER = {"type": "compare", "left": "close", "op": "<", "right": {"const": "0"}}
HYPOTHESIS = (
    "This draft is a hypothesis fitted to past trades. It is not the bot's actual logic: "
    "different rules can produce the same trades, and nothing here was read from the bot itself."
)


def _load_bars(
    db: Session, instrument_id: str, timeframe: str, first: datetime, last: datetime
) -> list[Bar] | None:
    """Bars from a warm-up before the first entry to the last exit, oldest first. None when the
    span holds more than MAX_BARS."""
    base = select(
        Candle.ts_utc, Candle.open, Candle.high, Candle.low, Candle.close, Candle.volume
    ).where(Candle.instrument_id == instrument_id, Candle.timeframe == timeframe)
    start = bucket_start(first, timeframe)
    span = db.execute(
        base.where(Candle.ts_utc >= start, Candle.ts_utc <= last)
        .order_by(Candle.ts_utc.asc())
        .limit(MAX_BARS + 1)
    ).all()
    if len(span) > MAX_BARS:
        return None
    warm = db.execute(
        base.where(Candle.ts_utc < start)
        .order_by(Candle.ts_utc.desc())
        .limit(rule_match.WARMUP_BARS)
    ).all()
    return [
        Bar(ts=as_utc(r[0]), open=r[1], high=r[2], low=r[3], close=r[4], volume=r[5])
        for r in [*reversed(warm), *span]
    ]


def _stored_range(db: Session, instrument_id: str, timeframe: str) -> str:
    low, high = db.execute(
        select(func.min(Candle.ts_utc), func.max(Candle.ts_utc)).where(
            Candle.instrument_id == instrument_id, Candle.timeframe == timeframe
        )
    ).one()
    if low is None:
        return f"it has no {timeframe} bars at all"
    return (
        f"its {timeframe} bars run from {to_ist(as_utc(low)).date().isoformat()} to "
        f"{to_ist(as_utc(high)).date().isoformat()}"
    )


def _group(condition: dict[str, Any]) -> dict[str, Any]:
    return {"type": "group", "op": "AND", "conditions": [dict(condition)]}


class TradeHistoryAnalyser:
    descriptor = ImporterDescriptor(
        id="trade_history",
        name="Trade history (CSV): work out the rules",
        kinds=("csv",),
        markets=("india",),
        help=(
            "A CSV of a bot's past trades, one closed trade per row, with a header row. Columns: "
            "entry_time, exit_time, side (long/buy or short/sell), entry_price, exit_price; "
            "optional quantity and symbol. Times are ISO 8601; without an offset they are read "
            "as IST. Choose the instrument and timeframe to compare against: the trades are "
            "lined up with the bars stored here. The result describes the trades, reads the stop, "
            "target and exit time from them where they are clear, and tests a fixed list of "
            f"common entry rules. It needs at least {MIN_TRADES} trades. The draft is a "
            "hypothesis to backtest, not the bot's actual logic."
        ),
        example="entry_time,exit_time,side,entry_price,exit_price,quantity\n"
        "2026-11-26T09:45:00+05:30,2026-11-26T11:30:00+05:30,long,24510.5,24755.6,50\n"
        "2026-11-26T12:15:00+05:30,2026-11-26T13:00:00+05:30,short,24700,24823.5,50",
        options=(
            OptionSpec(
                "instrument_id",
                "Instrument to compare against",
                help="An instrument on this platform whose stored bars cover the trades.",
            ),
            OptionSpec(
                "timeframe",
                "Timeframe",
                help="The bar size the bot most likely works on.",
                choices=get_args(Timeframe),
            ),
        ),
    )

    def analyse(self, source: ImportSource, context: AnalysisContext) -> ImportResult:
        timeframe = source.options.get("timeframe", "")
        instrument_id = source.options.get("instrument_id", "")
        if timeframe not in get_args(Timeframe) or not instrument_id:
            return no_draft("choose the instrument and the timeframe to compare the trades with")
        parsed = parse_trades(source.content, timeframe)
        if isinstance(parsed, str):
            return no_draft(parsed)
        skipped = self._skipped_lines(parsed.skipped)
        if not parsed.trades:
            result = no_draft("no row holds a readable trade")
            result.unmapped = skipped
            return result
        instrument = context.db.get(Instrument, instrument_id)
        if instrument is None:
            return no_draft("the chosen instrument was not found")
        if is_fx(instrument):
            return no_draft(
                "trade history is compared in IST market hours and does not support Forex pairs"
            )

        trades, symbol_notes, symbol_error = self._one_symbol(parsed.trades, instrument.symbol)
        if symbol_error:
            return no_draft(symbol_error)
        description = describe(trades)
        evidence, reasons = infer_risk(trades, timeframe)
        summary: dict[str, Any] = {
            "instrument": {"id": instrument.id, "symbol": instrument.symbol},
            "timeframe": timeframe,
            "rows": parsed.rows,
            "trades": len(trades),
            "skipped_rows": len(parsed.skipped),
            "description": description,
            "risk_evidence": evidence,
            "min_trades": MIN_TRADES,
        }
        notes = [*self._describe_lines(description, instrument.symbol), *symbol_notes]
        if parsed.naive:
            notes.append(f"{parsed.naive} time(s) had no offset and were read as IST.")
        unmapped = list(skipped)
        if parsed.extra_columns:
            unmapped.append("Columns not used: " + ", ".join(parsed.extra_columns[:20]))

        def stop_here(message: str) -> ImportResult:
            return ImportResult(
                errors=[ImportIssue("source", message)],
                notes=[*notes, "No draft was made: " + message + "."],
                unmapped=unmapped,
                summary=summary,
            )

        if len(trades) < MIN_TRADES:
            return stop_here(
                f"the file has {len(trades)} readable trade(s); at least {MIN_TRADES} are needed "
                "before any rule is proposed, so only the description is given"
            )
        first, last = trades[0].entry, max(t.exit for t in trades)
        bars = _load_bars(context.db, instrument.id, timeframe, first, last)
        if bars is None:
            return stop_here(
                f"the trades span more than {MAX_BARS} {timeframe} bars; choose a larger "
                "timeframe or a shorter file"
            )
        index = {bar.ts: i for i, bar in enumerate(bars)}
        entry_bar = [index.get(bucket_start(t.entry, timeframe)) for t in trades]
        exit_bar = [index.get(bucket_start(t.exit, timeframe)) for t in trades]
        covered = sum(1 for j in entry_bar if j is not None)
        summary["coverage"] = {
            "bars": len(bars),
            "first_bar": bars[0].ts.isoformat() if bars else None,
            "last_bar": bars[-1].ts.isoformat() if bars else None,
            "trades_covered": covered,
            "trades_not_covered": len(trades) - covered,
        }
        if not covered:
            return stop_here(
                f"{instrument.symbol} has no {timeframe} bars covering these trades "
                f"({_stored_range(context.db, instrument.id, timeframe)}); load data for the "
                "period of the trades, or choose another instrument or timeframe"
            )
        if covered < len(trades):
            unmapped.append(
                f"{len(trades) - covered} trade(s) fall where {instrument.symbol} has no "
                f"{timeframe} bar; they were described but not used to test entry rules."
            )

        search, chosen = self._search(
            trades, reasons, bars, entry_bar, exit_bar, evidence, timeframe
        )
        summary["entry_search"] = search
        draft, risk_notes, risk_unmapped = self._draft(
            instrument.symbol, timeframe, evidence, chosen, description
        )
        notes.extend(risk_notes)
        unmapped.extend(risk_unmapped)
        notes.extend(search.pop("_notes"))
        unmapped.extend(search.pop("_unmapped"))
        confidence = search["confidence"]
        period = (
            f"before {to_ist(first).date().isoformat()} or after "
            f"{to_ist(last).date().isoformat()}"
        )
        notes.append(
            f"{HYPOTHESIS} Backtest it on a period the fit did not use ({period}) before "
            "relying on it; a good fit on these trades alone proves nothing."
        )
        return checked(
            ImportResult(
                draft=draft,
                confidence=confidence,
                notes=notes,
                unmapped=unmapped,
                summary=summary,
            )
        )

    # --- pieces ------------------------------------------------------------------------------

    @staticmethod
    def _skipped_lines(skipped: list[str]) -> list[str]:
        lines = skipped[:MAX_LISTED_ROWS]
        if len(skipped) > MAX_LISTED_ROWS:
            lines.append(f"and {len(skipped) - MAX_LISTED_ROWS} more row(s) that were not readable")
        return lines

    @staticmethod
    def _one_symbol(trades: list[Trade], wanted: str) -> tuple[list[Trade], list[str], str]:
        """A file with several symbols is narrowed to the chosen instrument's rows."""
        symbols = sorted({t.symbol for t in trades if t.symbol})
        if len(symbols) <= 1:
            if symbols and symbols[0] != wanted.upper():
                return trades, [
                    f"The file's symbol is {symbols[0]}; it was compared with {wanted} as chosen."
                ], ""
            return trades, [], ""
        kept = [t for t in trades if t.symbol == wanted.upper()]
        if not kept:
            return [], [], (
                f"the file holds {len(symbols)} symbols ({', '.join(symbols[:10])}) and none is "
                f"{wanted}; keep one symbol in the file or choose the matching instrument"
            )
        return kept, [
            f"The file holds {len(symbols)} symbols; only the {len(kept)} trade(s) in {wanted} "
            "were used."
        ], ""

    @staticmethod
    def _describe_lines(d: dict[str, Any], symbol: str) -> list[str]:
        held = d["holding_minutes"]
        busiest = max(d["entries_by_hour_ist"].items(), key=lambda item: item[1])
        lines = [
            f"Read {d['count']} trade(s) ({d['long']} long, {d['short']} short) over "
            f"{d['trading_days']} trading day(s), compared with {symbol}.",
            f"{d['wins']} won, {d['losses']} lost, {d['flat']} were flat (win rate "
            f"{d['win_rate']}). Typical gain {d['median_gain_pct'] or '-'}% and typical loss "
            f"{d['median_loss_pct'] or '-'}% of the entry price (medians).",
            f"Holding time: median {held['median']} min, 9 in 10 within {held['p90']} min, "
            f"longest {held['max']} min. "
            + (
                "Every trade closed the day it opened."
                if d["same_day"]["all"]
                else f"{d['same_day']['count']} of {d['count']} closed the day they opened."
            ),
            f"Most entries came in the hour from {busiest[0]}:00 IST ({busiest[1]} of "
            f"{d['count']}); by weekday: "
            + ", ".join(f"{day} {n}" for day, n in d["entries_by_weekday"].items())
            + ".",
        ]
        return lines

    def _search(
        self,
        trades: list[Trade],
        reasons: list[str],
        bars: list[Bar],
        entry_bar: list[int | None],
        exit_bar: list[int | None],
        evidence: dict[str, Any],
        timeframe: str,
    ) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        """Test the library against each side's entries. Returns the public search summary and,
        per side with a proposed rule, the chosen entry (and exit) candidate."""
        session = evidence["session"]
        allowed: list[bool] | None = None
        if session["found"]:
            start, end = time.fromisoformat(session["start"]), time.fromisoformat(session["end"])
            allowed = [start <= to_ist(bar.ts).time() < end for bar in bars]
        busy = [False] * len(bars)  # bars at whose close the bot held a position
        for j, k in zip(entry_bar, exit_bar, strict=True):
            if j is not None:
                for b in range(j, j + 1 if k is None else k):
                    busy[b] = True

        by_side = {
            side: [i for i, t in enumerate(trades) if t.side == side and entry_bar[i] is not None]
            for side in ("long", "short")
        }
        searched = [side for side, rows in by_side.items() if len(rows) >= MIN_TRADES]
        library = rule_match.candidates(timeframe, len(searched))
        cache = rule_match.SeriesCache(bars)
        signals: dict[str, list[int]] = {}

        def signal_bars(candidate: Candidate) -> list[int]:
            if candidate.key not in signals:
                signals[candidate.key] = cache.signals(candidate)
            return signals[candidate.key]

        notes: list[str] = []
        unmapped: list[str] = []
        chosen: dict[str, dict[str, Any]] = {}
        sides: dict[str, Any] = {}
        reach = rule_match.TOLERANCE_BARS + 1
        for side, rows in by_side.items():
            total = sum(1 for t in trades if t.side == side)
            if not total:
                continue
            info: dict[str, Any] = {"trades": total, "compared": len(rows), "proposed": False}
            sides[side] = info
            if side not in searched:
                info["reason"] = f"fewer than {MIN_TRADES} trades with bars"
                unmapped.append(
                    f"{side.capitalize()} entries: only {len(rows)} trade(s) could be compared "
                    f"(at least {MIN_TRADES} needed), so no {side} entry rule is proposed."
                )
                continue
            events = sorted(j for i in rows if (j := entry_bar[i]) is not None)
            ranked: list[tuple[Candidate, Score]] = sorted(
                (
                    (c, rule_match.score(signal_bars(c), events, allowed=allowed, busy=busy))
                    for c in library
                ),
                key=lambda pair: (-pair[1].f1, -pair[1].z),
            )  # the sort is stable, so equal scores keep the library's order
            info["candidates"] = [
                {"rank": n, "key": c.key, "label": c.label, **s.to_public()}
                for n, (c, s) in enumerate(ranked[:TOP_CANDIDATES], start=1)
            ]
            best, best_score = ranked[0]
            info["tier"] = best_score.tier
            line = (
                f"{side.capitalize()} entries: the best match of {len(library)} rules tried is "
                f'"{best.label}": {best_score.matched} of {best_score.events} entries had this '
                f"signal in the {reach} bars before them, where chance alone would give about "
                f"{best_score.expected_by_chance.quantize(Decimal(1))}. The rule fired "
                f"{best_score.signals} time(s) while the bot was free to trade; "
                f"{best_score.unmatched_signals} of those had no bot entry."
            )
            if best_score.tier == "none":
                notes.append(
                    line + " That is not clearly better than chance, so no entry rule is "
                    f"proposed for {side} trades and the draft's {side} entry never fires."
                )
                unmapped.append(
                    f"{side.capitalize()} entry rule: none of the {len(library)} rules tried "
                    "explains the entries."
                )
                continue
            info["proposed"] = True
            notes.append(
                line
                + (
                    " This is a strong match."
                    if best_score.tier == "strong"
                    else " This is a weak match: better than chance, but it misses entries or "
                    "fires far more often than the bot traded, so the bot probably uses a "
                    "condition this search does not know."
                )
            )
            if best_score.same_bar:
                notes.append(
                    f"{best_score.same_bar} more {side} entr(ies) had the signal on the bar in "
                    "which the bot entered: the bot may act inside a bar, where this platform "
                    "enters at the next bar's open."
                )
            if len(ranked) > 1 and best_score.f1 - ranked[1][1].f1 < Decimal("0.05"):
                notes.append(
                    f'The runner-up, "{ranked[1][0].label}", scores almost the same; these '
                    "trades cannot tell the two apart."
                )
            chosen[side] = {"entry": best, "tier": best_score.tier, "exit": None}
            pick = chosen[side]
            self._exit_rule(
                side, rows, reasons, exit_bar, best, signal_bars, pick, info, notes, unmapped
            )

        tried = len(library) * len(searched)
        strong = bool(sides) and all(
            info.get("tier") == "strong" and info["compared"] >= MIN_TRADES_FOR_MEDIUM
            for info in sides.values()
        )
        notes.append(
            f"{tried} candidate rule(s) were tried in all (cap {rule_match.MAX_CANDIDATES}), from "
            "a fixed list. The more rules are tried, the more likely one fits by chance, which "
            "is why a match must be far above chance before it is proposed."
        )
        return {
            "candidates_tried": tried,
            "max_candidates": rule_match.MAX_CANDIDATES,
            "tolerance_bars": rule_match.TOLERANCE_BARS,
            "sides": sides,
            "confidence": "medium" if strong else "low",
            "confidence_reason": (
                f"every side has a strong match on at least {MIN_TRADES_FOR_MEDIUM} trades"
                if strong
                else "no strong match on enough trades for every side the bot trades"
            ),
            "_notes": notes,
            "_unmapped": unmapped,
        }, chosen

    @staticmethod
    def _exit_rule(
        side: str,
        rows: list[int],
        reasons: list[str],
        exit_bar: list[int | None],
        entry: Candidate,
        signal_bars: Any,
        chosen: dict[str, Any],
        info: dict[str, Any],
        notes: list[str],
        unmapped: list[str],
    ) -> None:
        """Exits not explained by the stop, target or clock: test one rule only, the reverse of
        the entry rule."""
        open_ended = sorted(
            k for i in rows if reasons[i] == "other" and (k := exit_bar[i]) is not None
        )
        if len(open_ended) < MIN_CLUSTER or len(open_ended) * 5 < len(rows):
            if open_ended:
                unmapped.append(
                    f"{len(open_ended)} {side} exit(s) are not at the stop, the target or the "
                    "exit time, and are too few to test an exit rule."
                )
            return
        mirror = entry.mirrored()
        result = rule_match.score(signal_bars(mirror), open_ended)
        info["exit_rule"] = {"key": mirror.key, "label": mirror.label, **result.to_public()}
        if result.recall >= EXIT_RULE_RECALL and result.z >= rule_match.WEAK_Z:
            chosen["exit"] = mirror
            notes.append(
                f'{side.capitalize()} exits: {result.matched} of {len(open_ended)} exits that '
                f'are not at the stop, target or exit time follow "{mirror.label}" (the reverse '
                "of the entry rule), so it is used as the exit rule."
            )
        else:
            unmapped.append(
                f"{len(open_ended)} {side} exit(s) are not explained by the stop, the target, "
                "the exit time or the reverse of the entry rule; the draft has no rule for them."
            )

    @staticmethod
    def _draft(
        symbol: str,
        timeframe: str,
        evidence: dict[str, Any],
        chosen: dict[str, dict[str, Any]],
        description: dict[str, Any],
    ) -> tuple[dict[str, Any], list[str], list[str]]:
        notes: list[str] = []
        unmapped: list[str] = []
        stop, target = evidence["stop"], evidence["target"]
        time_exit, session, sizing = evidence["time_exit"], evidence["session"], evidence["sizing"]

        risk: dict[str, Any] = {}
        if sizing["found"]:
            risk["position_sizing"] = {"method": "fixed_qty", "value": sizing["fixed_quantity"]}
            notes.append(
                f"Size: every trade was {sizing['fixed_quantity']} units, so a fixed quantity "
                "is used."
            )
        else:
            risk["position_sizing"] = {"method": "percent_capital", "value": DEFAULT_SIZE_PCT}
            unmapped.append(
                f"Position size: not readable from the trades; the default of {DEFAULT_SIZE_PCT}% "
                "of capital is used."
            )
        if stop["found"]:
            risk["stop_loss"] = {"method": "percent", "value": stop["value_pct"]}
            notes.append(
                f"Stop: {stop['at_level']} of {stop['of']} losing trades ended about "
                f"{stop['value_pct']}% against the entry and {stop['beyond']} lost more, so a "
                f"{stop['value_pct']}% stop is likely ({stop['strength']} evidence)."
            )
        else:
            risk["stop_loss"] = {"method": "percent", "value": DEFAULT_STOP_PCT}
            unmapped.append(
                f"Stop loss: the losses do not cluster at one level; the default of "
                f"{DEFAULT_STOP_PCT}% is used. Check it against the typical loss above."
            )
        if target["found"]:
            risk["target"] = {"method": "percent", "value": target["value_pct"]}
            ratio = evidence.get("reward_ratio")
            notes.append(
                f"Target: {target['at_level']} of {target['of']} winning trades ended about "
                f"{target['value_pct']}% in favour, so a {target['value_pct']}% target is likely "
                f"({target['strength']} evidence)"
                + (f"; that is {ratio} times the stop." if ratio else ".")
            )
        else:
            unmapped.append("Target: the gains do not cluster at one level; no target is set.")
        risk["trailing_stop"] = {"enabled": False}
        unmapped.append(
            "Trailing stop: not examined; it cannot be read from entry and exit prices alone."
        )

        context: dict[str, Any] = {"timeframe": timeframe}
        if session["found"]:
            context["session_filter"] = {"start": session["start"], "end": session["end"]}
            notes.append(
                f"Entry hours: entries fall between {session['earliest_entry']} and "
                f"{session['latest_entry']} IST, so rules are checked from {session['start']} to "
                f"{session['end']} IST. This is a time filter read from the trades."
            )
        elif timeframe != "1d":
            unmapped.append("Entry hours: no narrower window than the whole session was found.")
        uses_exit_time = bool(
            time_exit["found"] and (not session["found"] or time_exit["time"] > session["start"])
        )
        if uses_exit_time:
            context["exit_time"] = time_exit["time"]
            notes.append(
                f"Time exit: {time_exit['exits_at_time']} of {time_exit['of']} exits that are "
                f"not at the stop or target came at {time_exit['time']} IST and "
                f"{time_exit['later']} came later, so positions are closed at that time "
                f"({time_exit['strength']} evidence)."
            )
        elif timeframe != "1d":
            unmapped.append(
                "Time exit: exits do not share one clock time"
                + (
                    "; every trade closed the day it opened, which the platform's own "
                    "end-of-day square-off covers for intraday equity."
                    if description["same_day"]["all"]
                    else "; no exit time is set."
                )
            )

        indicators: dict[str, dict[str, Any]] = {}
        groups: dict[str, dict[str, Any]] = {}
        for side, prefix in (("long", ""), ("short", "short_")):
            pick = chosen.get(side)
            for part in ("entry", "exit"):
                candidate: Candidate | None = pick[part] if pick else None
                groups[prefix + part] = _group(candidate.condition() if candidate else _NEVER)
                for spec in candidate.indicator_specs() if candidate else ():
                    indicators[spec["id"]] = spec
        shorts = "short" in chosen
        version = "1.3" if uses_exit_time else "1.1" if shorts else "1.0"
        draft: dict[str, Any] = {
            "dsl_schema_version": version,
            "meta": {
                "name": f"Hypothesis from trade history ({symbol} {timeframe})"[:120],
                "description": "Fitted to a bot's past trades. A hypothesis to backtest, not "
                "the bot's actual logic.",
            },
            "context": context,
            "indicators": list(indicators.values()),
            "entry": groups["entry"],
            "exit": groups["exit"],
            "risk": risk,
        }
        if shorts:
            draft["short_entry"] = groups["short_entry"]
            draft["short_exit"] = groups["short_exit"]
        return draft, notes, unmapped


registry.register_analyser(TradeHistoryAnalyser())
