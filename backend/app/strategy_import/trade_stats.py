"""What a list of closed trades shows: reading the CSV, the description in numbers, and the
evidence for a stop, target, time exit, entry session and size (D109, docs/26).

Pure: no database and no bars. Prices and percents are Decimal. Clock times and days are IST.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.sessions import SESSION_CLOSE, SESSION_OPEN
from app.core.time import IST, to_ist
from app.data.aggregate import bucket_start, interval

MIN_TRADES = 20  # fewer trades (in the file, or on one side): no entry rule is proposed
MAX_TRADES = 2000
MIN_CLUSTER = 8  # exits at one level before it is read as a stop or a target
MIN_TIME_EXITS = 5
CLUSTER_BAND = Decimal("1.15")  # a level's members lie within 15 percent of each other
CLUSTER_FLOOR = Decimal("0.02")  # ... or within 0.02 percentage points, for very tight stops
CLUSTER_SHARE = Decimal("0.4")  # of all losses (or gains) that sit at the level
CLUSTER_SHARE_STRONG = Decimal("0.8")
CLUSTER_BEYOND = Decimal("0.1")  # at most this share of losses may be larger than the stop
TIME_EXIT_SHARE = Decimal("0.6")  # of exits not at the stop or target that share one clock time

# Accepted header names, compared after lower-casing and turning spaces, dots and hyphens into
# underscores ("Entry Time" -> entry_time). The first one found is used.
COLUMNS: dict[str, tuple[str, ...]] = {
    "entry_time": (
        "entry_time",
        "entry_timestamp",
        "entry_datetime",
        "entry_date",
        "open_time",
        "opened_at",
        "time_in",
    ),
    "exit_time": (
        "exit_time",
        "exit_timestamp",
        "exit_datetime",
        "exit_date",
        "close_time",
        "closed_at",
        "time_out",
    ),
    "side": ("side", "direction", "type", "position", "action"),
    "entry_price": ("entry_price", "entry", "open_price", "price_in", "avg_entry_price"),
    "exit_price": ("exit_price", "exit", "close_price", "price_out", "avg_exit_price"),
    "quantity": ("quantity", "qty", "size", "lots", "units"),
    "symbol": ("symbol", "instrument", "ticker", "scrip"),
}
REQUIRED = ("entry_time", "exit_time", "side", "entry_price", "exit_price")
SIDES = {
    "long": "long",
    "buy": "long",
    "l": "long",
    "b": "long",
    "short": "short",
    "sell": "short",
    "s": "short",
}
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_DATE_ONLY_CHARS = 10
_HEADER_GAPS = re.compile(r"[\s.\-]+")
_HUNDRED = Decimal(100)
_Q = Decimal("0.01")


@dataclass(frozen=True)
class Trade:
    entry: datetime  # UTC
    exit: datetime  # UTC
    side: str  # "long" | "short"
    entry_price: Decimal
    exit_price: Decimal
    qty: Decimal | None
    symbol: str

    @property
    def pnl_pct(self) -> Decimal:
        """Gain as a percent of the entry price; negative for a loss."""
        move = (self.exit_price - self.entry_price) / self.entry_price * _HUNDRED
        return move if self.side == "long" else -move


@dataclass
class Parsed:
    trades: list[Trade]
    rows: int
    skipped: list[str]
    extra_columns: list[str]
    naive: int


def _two(value: Decimal) -> str:
    return str(value.quantize(_Q))


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def _hhmm(value: time) -> str:
    return value.strftime("%H:%M")


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def _clock(minutes: int) -> str:
    minutes = max(0, min(23 * 60 + 59, minutes))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _parse_ts(text: str, need_time: bool) -> tuple[datetime, bool] | str:
    """(UTC time, had an offset), or the reason it cannot be used. No offset means IST."""
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return "is not an ISO 8601 date and time"
    if need_time and len(text) <= _DATE_ONLY_CHARS:
        return "has no time of day"
    aware = parsed.tzinfo is not None
    try:
        return (parsed if aware else IST.localize(parsed)).astimezone(UTC), aware
    except (OverflowError, ValueError):
        return "is out of range"


def _parse_number(text: str) -> Decimal | None:
    try:
        value = Decimal(text.replace(",", ""))
    except (InvalidOperation, ValueError):
        return None
    return value if value.is_finite() and value > 0 else None


def parse_trades(content: str, timeframe: str) -> Parsed | str:
    """Read the CSV. Returns the reason as text when nothing can be read from it."""
    try:
        rows = list(csv.reader(io.StringIO(content, newline="")))
    except csv.Error as exc:
        return f"the text is not a readable CSV: {exc}"
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if not rows:
        return "the CSV has no rows"
    header = [_HEADER_GAPS.sub("_", cell.strip().lower()).strip("_") for cell in rows[0]]
    cols: dict[str, int] = {}
    for field, names in COLUMNS.items():
        found = next((name for name in names if name in header), None)
        if found is not None:
            cols[field] = header.index(found)
    missing = [name for name in REQUIRED if name not in cols]
    if missing:
        return (
            "the first row must be a header with the columns entry_time, exit_time, side, "
            f"entry_price and exit_price; not found: {', '.join(missing)} "
            f"(the header has: {', '.join(c[:30] or '(blank)' for c in header[:12])})"
        )
    body = rows[1:]
    if len(body) > MAX_TRADES:
        return f"the CSV has {len(body)} rows; the limit is {MAX_TRADES}"

    trades: list[Trade] = []
    skipped: list[str] = []
    naive = 0
    need_time = timeframe != "1d"
    width = max(cols[name] for name in REQUIRED)
    for number, row in enumerate(body, start=2):  # 1 is the header
        cells = [cell.strip() for cell in row]
        if width >= len(cells):
            skipped.append(f"row {number}: too few columns")
            continue
        side = SIDES.get(cells[cols["side"]].lower())
        if side is None:
            skipped.append(f"row {number}: side '{cells[cols['side']][:30]}' is not known")
            continue
        stamps = []
        for name in ("entry_time", "exit_time"):
            parsed = _parse_ts(cells[cols[name]], need_time)
            if isinstance(parsed, str):
                skipped.append(f"row {number}: {name} '{cells[cols[name]][:30]}' {parsed}")
                break
            stamps.append(parsed)
        if len(stamps) < 2:
            continue
        entry_price = _parse_number(cells[cols["entry_price"]])
        exit_price = _parse_number(cells[cols["exit_price"]])
        if entry_price is None or exit_price is None:
            skipped.append(f"row {number}: a price is not a positive number")
            continue
        if stamps[1][0] < stamps[0][0]:
            skipped.append(f"row {number}: the exit is before the entry")
            continue
        qty = symbol = None
        if "quantity" in cols and cols["quantity"] < len(cells):
            qty = _parse_number(cells[cols["quantity"]])
        if "symbol" in cols and cols["symbol"] < len(cells):
            symbol = cells[cols["symbol"]].upper()[:50]
        naive += sum(1 for _, aware in stamps if not aware)
        trades.append(
            Trade(stamps[0][0], stamps[1][0], side, entry_price, exit_price, qty, symbol or "")
        )
    used = set(cols.values())
    extra = [name or f"column {i + 1}" for i, name in enumerate(header) if i not in used]
    trades.sort(key=lambda t: (t.entry, t.exit))
    return Parsed(trades, len(body), skipped, extra, naive)


def describe(trades: list[Trade]) -> dict[str, Any]:
    """What the trades show, in numbers. Clock times and days are IST."""
    gains = [t.pnl_pct for t in trades if t.pnl_pct > 0]
    losses = [-t.pnl_pct for t in trades if t.pnl_pct < 0]
    held = sorted((t.exit - t.entry) // timedelta(minutes=1) for t in trades)
    same_day = sum(1 for t in trades if to_ist(t.entry).date() == to_ist(t.exit).date())
    hours = Counter(f"{to_ist(t.entry).hour:02d}" for t in trades)
    days = Counter(WEEKDAYS[to_ist(t.entry).weekday()] for t in trades)
    count = len(trades)
    return {
        "count": count,
        "long": sum(1 for t in trades if t.side == "long"),
        "short": sum(1 for t in trades if t.side == "short"),
        "first_entry": trades[0].entry.isoformat(),
        "last_exit": max(t.exit for t in trades).isoformat(),
        "trading_days": len({to_ist(t.entry).date() for t in trades}),
        "holding_minutes": {
            "min": held[0],
            "median": held[count // 2],
            "p90": held[min(count - 1, (count * 9) // 10)],
            "max": held[-1],
        },
        "same_day": {"count": same_day, "all": same_day == count},
        "entries_by_hour_ist": dict(sorted(hours.items())),
        "entries_by_weekday": {day: days[day] for day in WEEKDAYS if days[day]},
        "wins": len(gains),
        "losses": len(losses),
        "flat": count - len(gains) - len(losses),
        "win_rate": _two(Decimal(len(gains)) / Decimal(count)),
        "median_gain_pct": _two(median(gains)) if gains else None,
        "median_loss_pct": _two(median(losses)) if losses else None,
    }


def _level(values: list[Decimal]) -> dict[str, Any]:
    """Do these losses (or gains), as positive percents, cluster at one level?

    The densest band is found; it counts as a stop or a target only when enough trades sit in it
    and few lie beyond it (a stop is the largest loss a trade normally takes)."""
    evidence: dict[str, Any] = {"found": False, "of": len(values), "strength": "none"}
    if len(values) < MIN_CLUSTER:
        return evidence
    ordered = sorted(values)
    best = (0, 0)
    right = 0
    for left, low in enumerate(ordered):
        right = max(right, left)
        top = max(low * CLUSTER_BAND, low + CLUSTER_FLOOR)
        while right + 1 < len(ordered) and ordered[right + 1] <= top:
            right += 1
        if right - left > best[1] - best[0]:
            best = (left, right)
    members = ordered[best[0] : best[1] + 1]
    share = Decimal(len(members)) / Decimal(len(ordered))
    beyond = len(ordered) - 1 - best[1]
    evidence.update(
        value_pct=_two(max(median(members), _Q)),
        at_level=len(members),
        share=_two(share),
        beyond=beyond,
    )
    if (
        len(members) >= MIN_CLUSTER
        and share >= CLUSTER_SHARE
        and Decimal(beyond) <= CLUSTER_BEYOND * len(ordered)
    ):
        evidence["found"] = True
        evidence["strength"] = "strong" if share >= CLUSTER_SHARE_STRONG else "moderate"
        evidence["_band"] = (members[0], members[-1])
    return evidence


def _in_band(evidence: dict[str, Any], value: Decimal) -> bool:
    band = evidence.get("_band")
    return band is not None and band[0] <= value <= band[1]


def infer_risk(trades: list[Trade], timeframe: str) -> tuple[dict[str, Any], list[str]]:
    """Evidence for the stop, target, time exit, entry session and size, and how each trade
    ended ("stop", "target", "time" or "other")."""
    stop = _level([-t.pnl_pct for t in trades if t.pnl_pct < 0])
    target = _level([t.pnl_pct for t in trades if t.pnl_pct > 0])
    reasons = [
        "stop"
        if t.pnl_pct < 0 and _in_band(stop, -t.pnl_pct)
        else "target"
        if t.pnl_pct > 0 and _in_band(target, t.pnl_pct)
        else "other"
        for t in trades
    ]
    stop.pop("_band", None)
    target.pop("_band", None)
    evidence: dict[str, Any] = {"stop": stop, "target": target}
    if stop["found"] and target["found"]:
        evidence["reward_ratio"] = _two(Decimal(target["value_pct"]) / Decimal(stop["value_pct"]))

    intraday = timeframe != "1d"
    time_exit: dict[str, Any] = {"found": False, "strength": "none"}
    session: dict[str, Any] = {"found": False}
    if intraday:
        exit_clock = [to_ist(bucket_start(t.exit, timeframe)).time() for t in trades]
        open_ended = [c for c, reason in zip(exit_clock, reasons, strict=True) if reason == "other"]
        if open_ended:
            at, count = Counter(open_ended).most_common(1)[0]
            later = sum(1 for c in exit_clock if c > at)
            time_exit.update(time=_hhmm(at), exits_at_time=count, of=len(open_ended), later=later)
            if (
                count >= MIN_TIME_EXITS
                and Decimal(count) >= TIME_EXIT_SHARE * len(open_ended)
                and later * 20 <= len(trades)
            ):
                time_exit["found"] = True
                time_exit["strength"] = "strong" if count >= 2 * MIN_CLUSTER else "moderate"
                reasons = [
                    "time" if reason == "other" and c == at else reason
                    for c, reason in zip(exit_clock, reasons, strict=True)
                ]
        entry_clock = [to_ist(bucket_start(t.entry, timeframe)).time() for t in trades]
        step = interval(timeframe) // timedelta(minutes=1)
        earliest, latest = min(entry_clock), max(entry_clock)
        # The rule is decided on the bar before the entry bar, so the window opens one bar early.
        start = max(_minutes(SESSION_OPEN), _minutes(earliest) - step)
        end = _minutes(latest) + step
        session.update(earliest_entry=_hhmm(earliest), latest_entry=_hhmm(latest))
        whole_day = start <= _minutes(SESSION_OPEN) and end >= _minutes(SESSION_CLOSE)
        if len(trades) >= MIN_TRADES and start < end and not whole_day:
            session.update(found=True, start=_clock(start), end=_clock(end))
    evidence["time_exit"] = time_exit
    evidence["session"] = session

    quantities = [t.qty for t in trades if t.qty is not None]
    sizing: dict[str, Any] = {"found": False}
    if len(quantities) == len(trades):
        sizing["median_quantity"] = _plain(median(quantities))
        if len(set(quantities)) == 1:
            sizing.update(found=True, fixed_quantity=sizing["median_quantity"])
    evidence["sizing"] = sizing
    evidence["exit_reasons"] = dict(sorted(Counter(reasons).items()))
    return evidence, reasons
