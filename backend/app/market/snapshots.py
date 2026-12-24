"""NSE CM bhavcopy snapshots, heatmap and movers (C-3, D132; spec docs/16 section 8).

The owner imports NSE's free end-of-day file; nothing is fetched from nseindia.com. A file is read
with a fixed column map and refused, never guessed, when it does not fit. Snapshots feed the
heatmap and movers only and never become chart bars (D63).
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.db.models import FnoUnderlying, Instrument, MarketSnapshot
from app.fno.layouts import CM_UDIFF_BHAVCOPY, check_columns

MAX_FILE_BYTES = 20 * 1024 * 1024  # unpacked; a real CM file is about 1 MB
SERIES = ("EQ", "BE")
UNIVERSES = ("fno", "all", "symbols")
MAX_SYMBOLS = 500
MAX_TILES = 500
MOVERS = 10
PCT = Decimal("0.01")

# (ltp, previous close) for an instrument from a fresh live quote, or None.
LivePrice = Callable[[Instrument], tuple[Decimal, Decimal] | None]


@dataclass(frozen=True)
class SnapshotRow:
    symbol: str
    series: str
    isin: str | None
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    prev_close: Decimal
    volume: int
    turnover: Decimal
    trades: int | None


@dataclass(frozen=True)
class ParsedFile:
    trade_date: date
    rows: list[SnapshotRow]
    skipped: dict[str, int]


def read_upload(data: bytes, file_name: str) -> str:
    """The CSV text of an upload: a .csv, or a .zip holding exactly one .csv."""
    name = file_name.lower()
    if name.endswith(".zip") or data[:2] == b"PK":
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise ValidationError(
                "the file is not a readable zip", details={"file": file_name}
            ) from exc
        members = [m for m in archive.infolist() if not m.is_dir()]
        if len(members) != 1 or not members[0].filename.lower().endswith(".csv"):
            raise ValidationError(
                "the zip must hold exactly one .csv file",
                details={"file": file_name, "members": [m.filename[:80] for m in members[:5]]},
            )
        member = members[0]
        if member.file_size > MAX_FILE_BYTES:
            raise ValidationError("the file is too large", details={"file": file_name})
        with archive.open(member) as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
        file_name = member.filename
    elif not name.endswith(".csv"):
        raise ValidationError(
            "send the NSE .zip or the .csv inside it", details={"file": file_name}
        )
    if len(data) > MAX_FILE_BYTES:
        raise ValidationError("the file is too large", details={"file": file_name})
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("the file is not UTF-8 text", details={"file": file_name}) from exc


def _decimal(raw: str | None, column: str, line: int) -> Decimal:
    try:
        value = Decimal((raw or "").strip())
    except InvalidOperation as exc:
        raise ValidationError(
            f"line {line}: {column} is not a number", details={"line": line, "column": column}
        ) from exc
    if not value.is_finite() or value < 0:
        raise ValidationError(
            f"line {line}: {column} is not a valid amount", details={"line": line, "column": column}
        )
    return value


def _date(raw: str | None, line: int) -> date:
    try:
        return date.fromisoformat((raw or "").strip())
    except ValueError as exc:
        raise ValidationError(
            f"line {line}: trade date is not YYYY-MM-DD", details={"line": line}
        ) from exc


def parse_cm_bhavcopy(text: str, file_name: str) -> ParsedFile:
    """Stock rows of series EQ and BE from one NSE CM UDiFF bhavcopy. One trading date per file."""
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip() for h in (reader.fieldnames or [])]
    reader.fieldnames = headers
    check_columns(headers, CM_UDIFF_BHAVCOPY, "NSE CM bhavcopy", file_name)
    col = CM_UDIFF_BHAVCOPY
    rows: list[SnapshotRow] = []
    dates: set[date] = set()
    seen: set[tuple[str, str]] = set()
    skipped: Counter[str] = Counter()
    for line, raw in enumerate(reader, start=2):
        if (raw.get(col["instrument_type"]) or "").strip() != "STK":
            skipped["not a stock"] += 1
            continue
        series = (raw.get(col["series"]) or "").strip()
        if series not in SERIES:
            skipped[f"series {series or 'blank'}"] += 1
            continue
        dates.add(_date(raw.get(col["trade_date"]), line))
        symbol = (raw.get(col["symbol"]) or "").strip().upper()
        if not symbol:
            raise ValidationError(f"line {line}: no symbol", details={"line": line})
        if (symbol, series) in seen:
            raise ValidationError(
                f"line {line}: {symbol} {series} appears twice", details={"line": line}
            )
        seen.add((symbol, series))
        prev_close = _decimal(raw.get(col["prev_close"]), col["prev_close"], line)
        close = _decimal(raw.get(col["close"]), col["close"], line)
        if prev_close == 0 or close == 0:
            skipped["no close or previous close"] += 1
            continue
        trades_raw = (raw.get(col["trades"]) or "").strip()
        rows.append(
            SnapshotRow(
                symbol=symbol,
                series=series,
                isin=(raw.get(col["isin"]) or "").strip() or None,
                open=_decimal(raw.get(col["open"]), col["open"], line),
                high=_decimal(raw.get(col["high"]), col["high"], line),
                low=_decimal(raw.get(col["low"]), col["low"], line),
                close=close,
                prev_close=prev_close,
                volume=int(_decimal(raw.get(col["volume"]), col["volume"], line)),
                turnover=_decimal(raw.get(col["turnover"]), col["turnover"], line),
                trades=int(_decimal(trades_raw, col["trades"], line)) if trades_raw else None,
            )
        )
    if len(dates) > 1:
        raise ValidationError(
            "the file holds more than one trading date",
            details={"dates": sorted(d.isoformat() for d in dates)[:5]},
        )
    if not rows:
        raise ValidationError(
            "the file has no stock rows of series EQ or BE", details={"skipped": dict(skipped)}
        )
    return ParsedFile(trade_date=dates.pop(), rows=rows, skipped=dict(skipped))


def _nse_equities(db: Session, symbols: Iterable[str]) -> dict[str, Instrument]:
    """Our NSE EQ instrument per symbol; one with a broker token wins over one without."""
    found: dict[str, Instrument] = {}
    wanted = sorted(set(symbols))
    for start in range(0, len(wanted), 1000):
        chunk = wanted[start : start + 1000]
        stmt = select(Instrument).where(
            Instrument.exchange == "NSE", Instrument.segment == "EQ", Instrument.symbol.in_(chunk)
        )
        for inst in db.scalars(stmt):
            current = found.get(inst.symbol)
            if current is None or (not current.instrument_token and inst.instrument_token):
                found[inst.symbol] = inst
    return found


def import_snapshot(db: Session, parsed: ParsedFile, now: datetime) -> dict[str, object]:
    """Store one file's rows, replacing anything stored for that date."""
    instruments = _nse_equities(db, (r.symbol for r in parsed.rows))
    db.execute(delete(MarketSnapshot).where(MarketSnapshot.trade_date == parsed.trade_date))
    for r in parsed.rows:
        inst = instruments.get(r.symbol)
        db.add(
            MarketSnapshot(
                trade_date=parsed.trade_date,
                symbol=r.symbol,
                series=r.series,
                isin=r.isin,
                instrument_id=inst.id if inst else None,
                open=r.open,
                high=r.high,
                low=r.low,
                close=r.close,
                prev_close=r.prev_close,
                volume=r.volume,
                turnover=r.turnover,
                trades=r.trades,
                source="bhavcopy",
                imported_at=now,
            )
        )
    db.commit()
    matched = sum(1 for r in parsed.rows if r.symbol in instruments)
    return {
        "trade_date": parsed.trade_date.isoformat(),
        "rows": len(parsed.rows),
        "matched": matched,
        "skipped": parsed.skipped,
    }


def list_snapshot_dates(db: Session, limit: int = 30) -> list[dict[str, object]]:
    stmt = (
        select(MarketSnapshot.trade_date, func.count())
        .group_by(MarketSnapshot.trade_date)
        .order_by(MarketSnapshot.trade_date.desc())
        .limit(limit)
    )
    return [{"trade_date": d.isoformat(), "rows": n} for d, n in db.execute(stmt)]


def fno_stock_symbols(db: Session) -> set[str]:
    stmt = select(FnoUnderlying.key).where(
        FnoUnderlying.kind == "stock",
        FnoUnderlying.active.is_(True),
        FnoUnderlying.segment == "NFO",
    )
    return {key.upper() for key in db.scalars(stmt)}


def _pct(change: Decimal, base: Decimal) -> Decimal:
    return (change * 100 / base).quantize(PCT)


def heatmap(
    db: Session,
    *,
    universe: str,
    symbols: list[str] | None = None,
    trade_date: date | None = None,
    live_price: LivePrice | None = None,
    limit: int = MAX_TILES,
) -> dict[str, object]:
    """Tiles (largest turnover first), breadth and movers for one universe on one imported date."""
    if universe not in UNIVERSES:
        raise ValidationError(
            f"unknown universe {universe!r}", details={"allowed": list(UNIVERSES)}
        )
    day = trade_date or db.scalar(select(func.max(MarketSnapshot.trade_date)))
    empty: dict[str, object] = {
        "trade_date": None,
        "universe": universe,
        "count": 0,
        "live": 0,
        "breadth": None,
        "tiles": [],
        "movers": {"gainers": [], "losers": [], "active": []},
    }
    if day is None:
        return empty
    stmt = select(MarketSnapshot).where(MarketSnapshot.trade_date == day)
    wanted: set[str] | None = None
    if universe == "fno":
        wanted = fno_stock_symbols(db)
    elif universe == "symbols":
        wanted = {s.strip().upper() for s in (symbols or []) if s.strip()}
        if len(wanted) > MAX_SYMBOLS:
            raise ValidationError(f"at most {MAX_SYMBOLS} symbols", details={"count": len(wanted)})
    if wanted is not None:
        stmt = stmt.where(MarketSnapshot.symbol.in_(sorted(wanted)))  # empty set: no rows
    snaps: dict[str, MarketSnapshot] = {}
    for snap in db.scalars(stmt):
        if snap.symbol not in snaps or snap.series == "EQ":  # EQ wins over BE
            snaps[snap.symbol] = snap
    instruments = (
        {
            i.id: i
            for i in db.scalars(
                select(Instrument).where(
                    Instrument.id.in_([s.instrument_id for s in snaps.values() if s.instrument_id])
                )
            )
        }
        if snaps
        else {}
    )
    tiles: list[dict[str, object]] = []
    for snap in snaps.values():
        inst = instruments.get(snap.instrument_id or "")
        price, prev, live = snap.close, snap.prev_close, False
        quote = live_price(inst) if live_price is not None and inst is not None else None
        if quote is not None:
            price, prev, live = quote[0], quote[1], True
        change = price - prev
        tiles.append(
            {
                "symbol": snap.symbol,
                "name": (inst.name if inst and inst.name else snap.symbol),
                "instrument_id": inst.id if inst else None,
                "series": snap.series,
                "price": str(price.quantize(PCT)),
                "prev_close": str(prev.quantize(PCT)),
                "change": str(change.quantize(PCT)),
                "change_pct": str(_pct(change, prev)),
                "volume": snap.volume,
                "turnover": str(snap.turnover),
                "live": live,
            }
        )
    tiles.sort(key=lambda t: Decimal(str(t["turnover"])), reverse=True)
    pct = {str(t["symbol"]): Decimal(str(t["change_pct"])) for t in tiles}
    by_pct = sorted(tiles, key=lambda t: (pct[str(t["symbol"])], str(t["symbol"])))
    breadth = {
        "advances": sum(1 for v in pct.values() if v > 0),
        "declines": sum(1 for v in pct.values() if v < 0),
        "unchanged": sum(1 for v in pct.values() if v == 0),
    }
    return {
        "trade_date": day.isoformat(),
        "universe": universe,
        "count": len(tiles),
        "live": sum(1 for t in tiles if t["live"]),
        "breadth": breadth,
        "tiles": tiles[: max(1, min(limit, MAX_TILES))],
        "movers": {
            "gainers": [t for t in reversed(by_pct) if pct[str(t["symbol"])] > 0][:MOVERS],
            "losers": [t for t in by_pct if pct[str(t["symbol"])] < 0][:MOVERS],
            "active": tiles[:MOVERS],
        },
    }
