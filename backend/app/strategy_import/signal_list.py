"""Importer `signal_list`: a CSV of timestamped signals (D106).

Rules cannot be worked out from signals alone, so the draft is the "Manual and outside signals"
template and the notes say so. The file is summarised; its signals are not imported or replayed.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, time
from typing import Any

from app.core.sessions import SESSION_CLOSE, SESSION_OPEN
from app.core.time import IST, to_ist
from app.fx import sessions as fx_sessions
from app.signals.sources import ACTIONS, ENTER_LONG, ENTER_SHORT, EXIT
from app.strategies.dsl import DSL_SCHEMA_VERSION_FX_SESSIONS
from app.strategies.templates import list_templates
from app.strategy_import import registry
from app.strategy_import.contract import (
    ImporterDescriptor,
    ImportResult,
    ImportSource,
    checked,
    no_draft,
)

TEMPLATE_ID = "manual_signals"
MAX_ROWS = 5000
MAX_LISTED_ROWS = 20
TIMESTAMP_COLUMNS = ("timestamp", "time", "datetime")
ACTION_COLUMNS = ("action", "signal")
PRICE_COLUMN = "price"
_DATE_ONLY_CHARS = 10  # "2026-11-27"


@dataclass(frozen=True)
class _Signal:
    at: datetime  # UTC
    action: str
    has_time: bool


def _template() -> dict[str, Any]:
    for template in list_templates():
        if template["id"] == TEMPLATE_ID:
            document: dict[str, Any] = template["dsl_json"]
            return document
    raise LookupError(TEMPLATE_ID)  # pragma: no cover - the template ships with the code


def _column(header: list[str], names: tuple[str, ...]) -> int | None:
    for name in names:
        if name in header:
            return header.index(name)
    return None


def _parse_ts(text: str, market: str) -> tuple[datetime, bool, bool] | None:
    """(UTC time, had an offset, had a time of day), or None when it cannot be read."""
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    aware = parsed.tzinfo is not None
    if not aware:
        parsed = IST.localize(parsed) if market == "india" else parsed.replace(tzinfo=UTC)
    try:
        return parsed.astimezone(UTC), aware, len(text) > _DATE_ONLY_CHARS
    except (OverflowError, ValueError):
        return None


def _hhmm(value: time) -> str:
    return value.strftime("%H:%M")


class SignalListImporter:
    descriptor = ImporterDescriptor(
        id="signal_list",
        name="Signal list (CSV)",
        kinds=("csv",),
        help=(
            "A CSV with a header row and the columns timestamp and action, plus an optional "
            "price. action is ENTER_LONG, ENTER_SHORT or EXIT. timestamp is ISO 8601; without an "
            "offset it is read as IST (Indian market) or UTC (Forex). The rules behind the "
            "signals cannot be worked out from the list, so the draft holds risk settings only."
        ),
        example="timestamp,action,price\n2026-11-27T09:32:00+05:30,ENTER_LONG,24510.5\n"
        "2026-11-27T11:05:00+05:30,EXIT,24580",
    )

    def run(self, source: ImportSource) -> ImportResult:
        try:
            rows = list(csv.reader(io.StringIO(source.content, newline="")))
        except csv.Error as exc:
            return no_draft(f"the text is not a readable CSV: {exc}")
        rows = [row for row in rows if any(cell.strip() for cell in row)]
        if not rows:
            return no_draft("the CSV has no rows")
        header = [cell.strip().lower() for cell in rows[0]]
        ts_col = _column(header, TIMESTAMP_COLUMNS)
        action_col = _column(header, ACTION_COLUMNS)
        if ts_col is None or action_col is None:
            return no_draft(
                "the first row must be a header with the columns timestamp and action "
                f"(found: {', '.join(c or '(blank)' for c in header[:12])})"
            )
        body = rows[1:]
        if len(body) > MAX_ROWS:
            return no_draft(f"the CSV has {len(body)} rows; the limit is {MAX_ROWS}")
        price_col = header.index(PRICE_COLUMN) if PRICE_COLUMN in header else None

        signals: list[_Signal] = []
        skipped: list[str] = []
        naive = with_price = 0
        for number, row in enumerate(body, start=2):  # 1 is the header
            cells = [cell.strip() for cell in row]
            if max(ts_col, action_col) >= len(cells):
                skipped.append(f"row {number}: too few columns")
                continue
            action = cells[action_col].upper()
            if action not in ACTIONS:
                skipped.append(f"row {number}: action '{cells[action_col][:40]}' is not known")
                continue
            parsed = _parse_ts(cells[ts_col], source.market)
            if parsed is None:
                skipped.append(f"row {number}: timestamp '{cells[ts_col][:40]}' is not readable")
                continue
            at, aware, has_time = parsed
            naive += 0 if aware else 1
            if price_col is not None and price_col < len(cells) and cells[price_col]:
                with_price += 1
            signals.append(_Signal(at, action, has_time))

        used = {ts_col, action_col} | ({price_col} if price_col is not None else set())
        extra = [name or f"column {i + 1}" for i, name in enumerate(header) if i not in used]
        if not signals:
            result = no_draft("no row holds a readable signal")
            result.unmapped = self._skipped_lines(skipped)
            return result

        entries = [s for s in signals if s.action != EXIT]
        if source.market == "forex":
            draft, sessions, session_notes, session_unmapped = self._forex(entries)
        else:
            draft, sessions, session_notes, session_unmapped = self._india(entries)

        by_action = Counter(s.action for s in signals)
        first, last = min(s.at for s in signals), max(s.at for s in signals)
        sides = [
            side
            for side, action in (("long", ENTER_LONG), ("short", ENTER_SHORT))
            if by_action[action]
        ]
        draft["meta"] = {
            "name": "Imported signal list",
            "description": "Risk settings for outside signals. The rules are not known.",
        }
        result = ImportResult(draft=draft, confidence="low")
        result.summary = {
            "rows": len(body),
            "signals": len(signals),
            "skipped_rows": len(skipped),
            "by_action": {action: by_action[action] for action in ACTIONS},
            "first_ts": first.isoformat(),
            "last_ts": last.isoformat(),
            "days": len(
                {to_ist(s.at).date() if source.market == "india" else s.at.date() for s in signals}
            ),
            "sides": sides,
            "with_price": with_price,
            "sessions": sessions,
        }
        result.notes = [
            f"Read {len(signals)} signal(s) from {first.date().isoformat()} to "
            f"{last.date().isoformat()} (UTC dates): {by_action[ENTER_LONG]} long entries, "
            f"{by_action[ENTER_SHORT]} short entries, {by_action[EXIT]} exits.",
            "The rules behind these signals cannot be worked out from the signals alone, so no "
            'rule was invented. The draft is the "Manual and outside signals" template: its '
            "entry and exit rules never fire, and it supplies the timeframe, position size, "
            "stop and trailing stop. Review every value; none of them comes from the file.",
            'To act on signals like these, deploy the saved strategy with "Signals come from: '
            'outside signals".',
            *session_notes,
        ]
        if naive:
            zone = "IST" if source.market == "india" else "UTC"
            result.notes.append(f"{naive} timestamp(s) had no offset and were read as {zone}.")
        result.unmapped = [
            f"The {len(signals)} signals themselves were not imported or replayed; only the "
            "summary was taken.",
            *session_unmapped,
        ]
        if with_price:
            result.unmapped.append(
                f"{with_price} price(s) were not used: fills come from the platform's own bars."
            )
        if extra:
            result.unmapped.append("Columns not used: " + ", ".join(extra[:20]))
        result.unmapped.extend(self._skipped_lines(skipped))
        return checked(result)

    @staticmethod
    def _skipped_lines(skipped: list[str]) -> list[str]:
        lines = skipped[:MAX_LISTED_ROWS]
        if len(skipped) > MAX_LISTED_ROWS:
            lines.append(f"and {len(skipped) - MAX_LISTED_ROWS} more row(s) that were not readable")
        return lines

    @staticmethod
    def _india(
        entries: list[_Signal],
    ) -> tuple[dict[str, Any], dict[str, Any], list[str], list[str]]:
        draft = _template()
        session = draft["context"]["session_filter"]
        start, end = time.fromisoformat(session["start"]), time.fromisoformat(session["end"])
        times = [to_ist(s.at).time() for s in entries if s.has_time]
        outside_nse = sum(1 for t in times if not SESSION_OPEN <= t <= SESSION_CLOSE)
        outside_draft = sum(1 for t in times if not start <= t < end)
        sessions: dict[str, Any] = {
            "timezone": "IST",
            "earliest_entry": _hhmm(min(times)) if times else None,
            "latest_entry": _hhmm(max(times)) if times else None,
            "entries_outside_nse_hours": outside_nse,
            "entries_outside_draft_session": outside_draft,
            "entries_without_time": len(entries) - len(times),
        }
        notes = []
        if times:
            notes.append(
                f"Entries in the file fall between {_hhmm(min(times))} and {_hhmm(max(times))} "
                f"IST. The draft keeps the template's entry session {session['start']} to "
                f"{session['end']} IST and its time exit; change them if they do not fit."
            )
        unmapped = []
        if outside_draft:
            unmapped.append(
                f"{outside_draft} entry signal(s) fall outside the draft's entry session "
                f"{session['start']} to {session['end']} IST and would not be taken"
                + (f" ({outside_nse} of them outside NSE hours)." if outside_nse else ".")
            )
        return draft, sessions, notes, unmapped

    @staticmethod
    def _forex(
        entries: list[_Signal],
    ) -> tuple[dict[str, Any], dict[str, Any], list[str], list[str]]:
        draft = _template()
        draft["dsl_schema_version"] = DSL_SCHEMA_VERSION_FX_SESSIONS
        context = draft["context"]
        context.pop("session_filter", None)  # IST clock times do not describe Forex hours
        context.pop("exit_time", None)
        timed = [s for s in entries if s.has_time]
        by_centre: Counter[str] = Counter()
        outside_all = closed = 0
        for signal in timed:
            active = fx_sessions.active_sessions(signal.at)
            by_centre.update(active)
            if not fx_sessions.is_open(signal.at):
                closed += 1
            elif not active:
                outside_all += 1
        seen = [name for name in fx_sessions.SESSIONS if by_centre[name]]
        sessions: dict[str, Any] = {
            "timezone": "UTC",
            "by_centre": {name: by_centre[name] for name in fx_sessions.SESSIONS},
            "entries_outside_all_centres": outside_all,
            "entries_while_market_closed": closed,
            "entries_without_time": len(entries) - len(timed),
        }
        notes = [
            "Forex draft (schema version 1.4): the template's IST entry session and time exit "
            "were removed, because they do not describe Forex hours."
        ]
        unmapped = []
        if seen and not outside_all:
            context["market_sessions"] = seen
            notes.append(
                "Entries are limited to the centres in which the file's entries occurred: "
                + ", ".join(seen)
                + ". This is a time filter taken from the file, not a trading rule; remove it "
                "to allow entries at any hour."
            )
        elif outside_all:
            notes.append(
                "No market-session filter was set, because some entries occurred outside the "
                "business hours of all four centres."
            )
        if closed:
            unmapped.append(
                f"{closed} entry signal(s) are dated while the Forex market is closed (the "
                "weekend) and could not be taken."
            )
        return draft, sessions, notes, unmapped


registry.register(SignalListImporter())
