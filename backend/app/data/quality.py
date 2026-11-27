"""Data-quality validation (D19): drops invalid/duplicate bars and flags gaps, outliers, off-session
bars."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from decimal import Decimal

from app.core.sessions import is_market_open
from app.core.time import to_ist
from app.data.timeframes import INTERVAL_SECONDS
from app.data.types import RawBar
from app.fx import sessions as fx_sessions

FLAG_GAP = "GAP"
FLAG_OUTLIER = "OUTLIER"
FLAG_OFF_SESSION = "OFF_SESSION"

OUTLIER_MOVE = Decimal("0.20")  # close-to-close move beyond 20% is flagged, not dropped
DAILY_GAP_DAYS = 7  # heuristic: holidays calendar is not loaded yet


@dataclass
class QualityReport:
    rows_read: int = 0
    rows_rejected_parse: int = 0
    rows_out_of_window: int = 0
    duplicates_dropped: int = 0
    invalid_ohlc_dropped: int = 0
    rows_already_present: int = 0
    rows_clean: int = 0
    gaps: int = 0
    outliers: int = 0
    off_session: int = 0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


def validate_bars(
    bars: Iterable[RawBar], timeframe: str, market: str = "IN"
) -> tuple[list[RawBar], QualityReport]:
    """`market` "FX" checks sessions and gaps against the 24-hour, five-day Forex week."""
    fx = market == "FX"
    report = QualityReport()
    seen: set[datetime] = set()
    ordered: list[RawBar] = []

    for bar in sorted(bars, key=lambda b: b.ts_utc):
        report.rows_read += 1
        if bar.ts_utc in seen:
            report.duplicates_dropped += 1
            continue
        if not _ohlc_valid(bar):
            report.invalid_ohlc_dropped += 1
            continue
        seen.add(bar.ts_utc)
        ordered.append(bar)

    clean: list[RawBar] = []
    prev: RawBar | None = None
    for bar in ordered:
        flags: list[str] = []
        if prev is not None:
            if (_is_fx_gap if fx else _is_gap)(prev.ts_utc, bar.ts_utc, timeframe):
                flags.append(FLAG_GAP)
                report.gaps += 1
            if abs(bar.close / prev.close - Decimal(1)) > OUTLIER_MOVE:
                flags.append(FLAG_OUTLIER)
                report.outliers += 1
        open_now = fx_sessions.is_open(bar.ts_utc) if fx else is_market_open(bar.ts_utc)
        if timeframe != "1d" and not open_now:
            flags.append(FLAG_OFF_SESSION)
            report.off_session += 1
        clean.append(replace(bar, flags=tuple(flags)))
        prev = bar

    report.rows_clean = len(clean)
    return clean, report


def _ohlc_valid(bar: RawBar) -> bool:
    prices = (bar.open, bar.high, bar.low, bar.close)
    if any(p <= 0 for p in prices):
        return False
    if (
        bar.high < bar.low
        or bar.high < max(bar.open, bar.close)
        or bar.low > min(bar.open, bar.close)
    ):
        return False
    if bar.volume < 0 or (bar.open_interest is not None and bar.open_interest < 0):
        return False
    return bar.spread is None or bar.spread >= 0


def _is_gap(prev_ts: datetime, ts: datetime, timeframe: str) -> bool:
    delta = (ts - prev_ts).total_seconds()
    if timeframe == "1d":
        return delta > DAILY_GAP_DAYS * 86400
    # Intraday: overnight/weekend breaks are normal; a gap is a missing bar within one IST day.
    same_day = to_ist(prev_ts).date() == to_ist(ts).date()
    return same_day and delta > INTERVAL_SECONDS[timeframe]


def _is_fx_gap(prev_ts: datetime, ts: datetime, timeframe: str) -> bool:
    """A missing bar while the market was open. The weekend closure is not a gap."""
    delta = (ts - prev_ts).total_seconds()
    if timeframe == "1d":
        return delta > DAILY_GAP_DAYS * 86400
    if delta <= INTERVAL_SECONDS[timeframe]:
        return False
    return fx_sessions.trading_day(prev_ts) == fx_sessions.trading_day(ts)
