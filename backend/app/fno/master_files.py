"""Bring the broker's public contract files in: download, check, import, and keep a log (D119).

Five files, each a complete set: NSE index derivatives, NSE stock derivatives, BSE index
derivatives, the NSE index list and the BSE index list. They are public downloads; nothing here
logs in to a broker or touches an order. The links are settings, never a value a request supplies.

A file is imported in one transaction. When anything in it is wrong (a download that failed, a
layout that does not match, a file far smaller than the last good one) the stored data is left
exactly as it was and the reason is kept in `fno_master_imports`, which the System screen shows.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import threading
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Final
from urllib.parse import urljoin

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.time import IST, now_utc, to_ist
from app.db.models import FnoMasterImport, FnoUnderlying, Instrument
from app.fno.indices import import_index_list
from app.fno.scrip_master import (
    import_scrip_master,
    index_digest,
    parse_index_list,
    parse_scrip_master,
    scrip_digest,
    snapshot_source,
    store_snapshot,
)
from app.fno.underlyings import link_spots, sync_underlyings

log = logging.getLogger(__name__)

SHRINK_LIMIT: Final = 0.5  # a file under half the size of the last good one is not trusted
RETRY_AFTER: Final = timedelta(minutes=30)
USER_AGENT: Final = "Mozilla/5.0 (compatible; Ragent contract-file refresh)"


@dataclass(frozen=True)
class FileKind:
    kind: str
    label: str
    setting: str  # the Settings attribute that holds the link
    contracts: bool  # a derivatives file; else an index list
    exchange: str  # NSE | BSE: the exchange of the instruments it makes


# Contract files first, so the lists that follow find the F&O underlyings they must link to.
FILE_KINDS: Final[tuple[FileKind, ...]] = (
    FileKind("nfo_index", "NSE index derivatives", "fno_master_url_nfo_index", True, "NSE"),
    FileKind("nfo_stock", "NSE stock derivatives", "fno_master_url_nfo_stock", True, "NSE"),
    FileKind("bfo_index", "BSE index derivatives", "fno_master_url_bfo_index", True, "BSE"),
    FileKind("nse_list", "NSE index list", "fno_master_url_nse_list", False, "NSE"),
    FileKind("bse_list", "BSE index list", "fno_master_url_bse_list", False, "BSE"),
)
KIND_BY_NAME: Final = {k.kind: k for k in FILE_KINDS}

Fetch = Callable[[str], bytes]
_LOCK = threading.Lock()


class DownloadFailed(AppError):
    code = "MASTER_DOWNLOAD_FAILED"
    http_status = 502


class FileRefused(AppError):
    code = "MASTER_FILE_REFUSED"
    http_status = 422


def download(url: str, settings: Settings | None = None) -> bytes:
    """The file's bytes: https only, with a time and a size limit; a one-file zip is opened."""
    cfg = settings or get_settings()
    if not url.lower().startswith("https://"):
        raise DownloadFailed("the link is not an https address")
    current = url
    try:
        for _ in range(5):
            with httpx.stream(
                "GET",
                current,
                timeout=cfg.fno_master_timeout_seconds,
                follow_redirects=False,
                headers={"User-Agent": USER_AGENT},
            ) as response:
                if response.is_redirect:
                    location = response.headers.get("location", "")
                    if not location:
                        raise DownloadFailed("the download redirect has no location")
                    redirected = urljoin(current, location)
                    if not redirected.lower().startswith("https://"):
                        raise DownloadFailed("the download redirected away from https")
                    current = redirected
                    continue
                if response.status_code != 200:
                    raise DownloadFailed(f"the download answered HTTP {response.status_code}")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > cfg.fno_master_max_bytes:
                        raise DownloadFailed("the file is larger than the allowed size")
                break
        else:
            raise DownloadFailed("the download has too many redirects")
    except httpx.HTTPError as exc:
        raise DownloadFailed(f"the download failed ({type(exc).__name__})") from exc
    data = bytes(body)
    if data[:2] == b"PK":
        data = _unzip(data, cfg.fno_master_max_bytes)
    return data


def _unzip(data: bytes, limit: int) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [n for n in archive.namelist() if not n.endswith("/")]
            if len(names) != 1:
                raise DownloadFailed("the archive does not hold exactly one file")
            info = archive.getinfo(names[0])
            if info.file_size > limit:
                raise DownloadFailed("the file is larger than the allowed size")
            return archive.read(info)
    except zipfile.BadZipFile as exc:
        raise DownloadFailed("the archive could not be opened") from exc


def _reason(exc: Exception) -> str:
    if isinstance(exc, AppError):
        extra = exc.details or {}
        missing = extra.get("missing")
        text = exc.message
        if missing:
            text += f" (missing columns: {', '.join(str(m) for m in missing)[:120]})"
        return text[:300]
    return f"{type(exc).__name__}: {exc}"[:300]


def _last_ok(db: Session, kind: str) -> FnoMasterImport | None:
    return db.scalar(
        select(FnoMasterImport)
        .where(FnoMasterImport.kind == kind, FnoMasterImport.status.in_(("ok", "unchanged")))
        .order_by(FnoMasterImport.started_at.desc())
        .limit(1)
    )


def _stock_keys(db: Session) -> set[str]:
    return set(
        db.scalars(
            select(FnoUnderlying.key).where(
                FnoUnderlying.kind == "stock", FnoUnderlying.source == "scrip_master"
            )
        )
    )


def import_file(
    db: Session,
    spec: FileKind,
    data: bytes,
    *,
    trigger: str,
    now: datetime,
    snapshot_date: date,
) -> FnoMasterImport:
    """Import one file's bytes. All or nothing: the log row says what happened, and a failure
    leaves the stored data as it was."""
    log_row = FnoMasterImport(
        kind=spec.kind,
        trigger=trigger,
        started_at=now,
        status="failed",
        reason="",
        snapshot_date=snapshot_date,
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        counts_json={},
    )
    try:
        text = data.decode("utf-8-sig")
        counts = (
            _import_contracts(db, spec, text, snapshot_date)
            if spec.contracts
            else _import_list(db, spec, text, snapshot_date)
        )
        previous = _last_ok(db, spec.kind)
        log_row.counts_json = counts
        changed = counts.get("snapshot") != "unchanged" or any(
            counts.get(key, 0)
            for key in (
                "contracts_created",
                "contracts_updated",
                "contracts_deactivated",
                "underlyings_created",
                "underlyings_deactivated",
                "indices_created",
                "indices_deactivated",
            )
        )
        log_row.status = "ok" if changed or previous is None else "unchanged"
        db.add(log_row)
        db.commit()
    except Exception as exc:  # the log row records why; the stored data is rolled back
        db.rollback()
        log_row.status = "failed"
        log_row.reason = _reason(exc)
        log_row.counts_json = {}
        db.add(log_row)
        db.commit()
        if not isinstance(exc, AppError):
            log.exception("contract file %s: import failed", spec.kind)
    log_row.finished_at = now_utc()
    db.commit()
    return log_row


def _check_size(db: Session, spec: FileKind, rows: int) -> None:
    previous = _last_ok(db, spec.kind)
    last = 0 if previous is None else int((previous.counts_json or {}).get("rows", 0))
    if rows == 0:
        raise FileRefused("the file lists nothing of this kind")
    if last and rows < last * SHRINK_LIMIT:
        raise FileRefused(
            f"the file lists {rows} rows, under half of the last good file's {last}; "
            "it looks incomplete and was not imported"
        )


def _import_contracts(
    db: Session, spec: FileKind, text: str, snapshot_date: date
) -> dict[str, Any]:
    parsed = parse_scrip_master(text, spec.label)
    if parsed.kind is not None and parsed.kind != spec.kind:
        raise FileRefused(
            f"this file holds {parsed.kind} contracts, but a {spec.kind} file was expected"
        )
    _check_size(db, spec, len(parsed.rows))
    report = import_scrip_master(db, parsed, snapshot_date, complete=True)
    synced = sync_underlyings(db, parsed, snapshot_date, complete=True)
    link_spots(db)
    return {
        "rows": len(parsed.rows),
        "ignored": parsed.ignored,
        "rejected": parsed.rejected,
        "rejected_reasons": dict(parsed.rejected_by.most_common(5)),
        "underlyings": len(parsed.underlyings),
        "contracts_created": report.contracts_created,
        "contracts_updated": report.contracts_updated,
        "contracts_deactivated": report.contracts_deactivated,
        "lot_rows_written": report.lot_rows_written,
        "underlyings_created": synced.created,
        "underlyings_updated": synced.updated,
        "underlyings_deactivated": synced.deactivated,
        "underlyings_reactivated": synced.reactivated,
        "snapshot": report.snapshot,
        "digest": scrip_digest(parsed.rows),
    }


def _import_list(db: Session, spec: FileKind, text: str, snapshot_date: date) -> dict[str, Any]:
    parsed = parse_index_list(text, spec.label, spec.exchange)
    _check_size(db, spec, len(parsed.indices))
    report = import_index_list(db, parsed, wanted_equities=_stock_keys(db))
    link_spots(db)
    digest = index_digest(parsed)
    snapshot = store_snapshot(
        db, snapshot_source(spec.kind), snapshot_date, digest, len(parsed.indices)
    )
    return {
        "rows": len(parsed.indices),
        "ignored": parsed.ignored,
        "rejected": parsed.rejected,
        "duplicates": parsed.duplicates[:10],
        "indices_created": report.created,
        "indices_updated": report.updated,
        "indices_deactivated": report.deactivated,
        "not_tradable": report.not_tradable,
        "equities_created": report.equities_created,
        "equities_updated": report.equities_updated,
        "snapshot": snapshot,
        "digest": digest,
    }


def refresh_all(
    factory: sessionmaker[Session],
    *,
    trigger: str,
    fetch: Fetch | None = None,
    now: datetime | None = None,
    settings: Settings | None = None,
    kinds: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Download and import every file (or the named kinds), each in its own session so that one
    bad file does not stop the others. Returns one result row per file. Only one refresh runs at a
    time; a second call returns a single row saying so."""
    cfg = settings or get_settings()
    if not _LOCK.acquire(blocking=False):
        return [{"kind": "all", "status": "busy", "reason": "a refresh is already running"}]
    try:
        moment = now or now_utc()
        day = to_ist(moment).date()
        results: list[dict[str, Any]] = []
        for spec in FILE_KINDS:
            if kinds is not None and spec.kind not in kinds:
                continue
            url = str(getattr(cfg, spec.setting))
            with factory() as db:
                if not url:
                    results.append(
                        {
                            "kind": spec.kind,
                            "label": spec.label,
                            "status": "off",
                            "reason": "no link set",
                        }
                    )
                    continue
                try:
                    data = (fetch or (lambda u: download(u, cfg)))(url)
                except Exception as exc:
                    row = FnoMasterImport(
                        kind=spec.kind,
                        trigger=trigger,
                        started_at=moment,
                        finished_at=now_utc(),
                        status="failed",
                        reason=_reason(exc),
                        snapshot_date=day,
                        sha256="",
                        size_bytes=0,
                        counts_json={},
                    )
                    db.add(row)
                    db.commit()
                    results.append(public_import(row, spec))
                    continue
                row = import_file(db, spec, data, trigger=trigger, now=moment, snapshot_date=day)
                results.append(public_import(row, spec))
        return results
    finally:
        _LOCK.release()


def public_import(row: FnoMasterImport, spec: FileKind | None = None) -> dict[str, Any]:
    spec = spec or KIND_BY_NAME.get(row.kind)
    return {
        "kind": row.kind,
        "label": None if spec is None else spec.label,
        "status": row.status,
        "reason": row.reason,
        "trigger": row.trigger,
        "started_at": row.started_at.isoformat(),
        "finished_at": None if row.finished_at is None else row.finished_at.isoformat(),
        "snapshot_date": None if row.snapshot_date is None else row.snapshot_date.isoformat(),
        "sha256": row.sha256,
        "size_bytes": row.size_bytes,
        "counts": row.counts_json or {},
    }


def status(db: Session) -> dict[str, Any]:
    """What the System screen shows: the latest attempt and the latest good import of each file,
    and the counts of what is stored."""
    files: list[dict[str, Any]] = []
    for spec in FILE_KINDS:
        latest = db.scalar(
            select(FnoMasterImport)
            .where(FnoMasterImport.kind == spec.kind)
            .order_by(FnoMasterImport.started_at.desc())
            .limit(1)
        )
        good = _last_ok(db, spec.kind)
        files.append(
            {
                "kind": spec.kind,
                "label": spec.label,
                "enabled": bool(getattr(get_settings(), spec.setting)),
                "latest": None if latest is None else public_import(latest, spec),
                "last_good": None if good is None else public_import(good, spec),
            }
        )
    counts: dict[str, dict[str, int]] = {}
    for kind, segment, active, n in db.execute(
        select(
            FnoUnderlying.kind, FnoUnderlying.segment, FnoUnderlying.active, func.count()
        ).group_by(FnoUnderlying.kind, FnoUnderlying.segment, FnoUnderlying.active)
    ):
        bucket = counts.setdefault(f"{kind}:{segment}", {"active": 0, "inactive": 0})
        bucket["active" if active else "inactive"] += int(n)
    indices = {
        exchange: int(n)
        for exchange, n in db.execute(
            select(Instrument.exchange, func.count())
            .where(Instrument.segment == "IDX", Instrument.instrument_token.is_not(None))
            .group_by(Instrument.exchange)
        )
    }
    not_tradable = int(
        db.scalar(
            select(func.count()).where(Instrument.segment == "IDX", Instrument.tradable.is_(False))
        )
        or 0
    )
    contracts = int(
        db.scalar(
            select(func.count()).where(
                Instrument.segment.in_(("FUT", "OPT")),
                Instrument.data_source == "scrip_master",
                Instrument.active.is_(True),
            )
        )
        or 0
    )
    return {
        "files": files,
        "underlyings": counts,
        "indices": indices,
        "indices_not_tradable": not_tradable,
        "contracts_active": contracts,
        "refresh_enabled": get_settings().fno_master_refresh_enabled,
        "refresh_at_ist": get_settings().fno_master_refresh_at_ist,
    }


# ------------------------------------------------------------------ the daily job


def _refresh_time(settings: Settings) -> time:
    hour, _, minute = settings.fno_master_refresh_at_ist.partition(":")
    return time(int(hour), int(minute or 0))


def _due(db: Session, now: datetime, at: time) -> bool:
    """Due when it is past the refresh time and today has no good import of every file, with a
    pause after a failure before the next try."""
    local = to_ist(now)
    if local.time() < at:
        return False
    day_start = IST.localize(datetime.combine(local.date(), time(0, 0)))
    for spec in FILE_KINDS:
        if not str(getattr(get_settings(), spec.setting)):
            continue
        latest_today = db.scalar(
            select(FnoMasterImport)
            .where(
                FnoMasterImport.kind == spec.kind,
                FnoMasterImport.started_at >= day_start,
            )
            .order_by(FnoMasterImport.started_at.desc())
            .limit(1)
        )
        if latest_today is not None and latest_today.status in ("ok", "unchanged"):
            if latest_today.status != "unchanged":
                continue
            retry_at = IST.localize(datetime.combine(local.date(), time(9, 5)))
            if local.time() >= time(9, 5):
                retried = db.scalar(
                    select(func.count()).where(
                        FnoMasterImport.kind == spec.kind,
                        FnoMasterImport.trigger == "daily",
                        FnoMasterImport.started_at >= retry_at,
                        FnoMasterImport.status.in_(("ok", "unchanged")),
                    )
                )
                if retried:
                    continue
            else:
                continue
        last = db.scalar(
            select(func.max(FnoMasterImport.started_at)).where(
                FnoMasterImport.kind == spec.kind, FnoMasterImport.started_at >= day_start
            )
        )
        if last is None:
            return True
        stamp = last if last.tzinfo else last.replace(tzinfo=now.tzinfo)
        if now - stamp >= RETRY_AFTER:
            return True
    return False


async def run_daily(
    stop: asyncio.Event, factory: sessionmaker[Session], settings: Settings | None = None
) -> None:
    """Once a day from the configured IST time, and again after a failure. It looks every minute
    and never raises: a failed day is a row in the log, not a stopped task."""
    cfg = settings or get_settings()
    at = _refresh_time(cfg)
    while not stop.is_set():
        try:
            with factory() as db:
                due = _due(db, now_utc(), at)
            if due:
                results = await asyncio.to_thread(refresh_all, factory, trigger="daily")
                log.info(
                    "contract files: %s",
                    ", ".join(f"{r.get('kind')}={r.get('status')}" for r in results),
                )
        except Exception:  # the loop must outlive any one failure
            log.exception("contract-file refresh loop failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            pass
