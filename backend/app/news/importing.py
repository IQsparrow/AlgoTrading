"""Import events from a CSV or JSON file: all rows or none, and the same file only once."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.time import now_utc
from app.db.models import NewsImportBatch
from app.news import service
from app.news.fields import FIELDS, clean_fields

MAX_BYTES = 1_000_000
MAX_ROWS = 2000
PREVIEW_ROWS = 50
ERROR_ROWS = 20
COLUMNS = ("ref", *FIELDS)


def _refuse(message: str) -> ValidationError:
    return ValidationError(message, details={"rows": []})


def _rows(filename: str, data: bytes) -> list[tuple[int, dict[str, Any]]]:
    """(line or item number, row) pairs. CSV counts the header as line 1."""
    if len(data) > MAX_BYTES:
        raise _refuse("the file is larger than 1 MB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _refuse("the file is not UTF-8 text") from None
    name = filename.lower()
    rows: list[tuple[int, dict[str, Any]]] = []
    if name.endswith(".json"):
        try:
            loaded = json.loads(text, parse_float=Decimal)
        except (json.JSONDecodeError, RecursionError):
            raise _refuse("the file is not valid JSON") from None
        if not isinstance(loaded, list) or not all(isinstance(item, dict) for item in loaded):
            raise _refuse("a JSON file must be a list of events")
        rows = list(enumerate(loaded, start=1))
    elif name.endswith(".csv"):
        reader = csv.reader(io.StringIO(text, newline=""))
        try:
            header = [cell.strip().lower() for cell in next(reader, [])]
            if len(set(header)) != len(header):
                raise _refuse("a column name appears twice")
            _known(header)
            for cells in reader:
                if not any(cell.strip() for cell in cells):
                    continue
                if len(cells) > len(header):
                    raise _refuse(f"line {reader.line_num} has more cells than the header")
                rows.append((reader.line_num, dict(zip(header, cells, strict=False))))
        except csv.Error:
            raise _refuse("the file is not valid CSV") from None
    else:
        raise _refuse("choose a .csv or .json file")
    if not rows:
        raise _refuse("the file has no events")
    if len(rows) > MAX_ROWS:
        raise _refuse(f"the file has more than {MAX_ROWS} events")
    return rows


def _known(names: list[str]) -> None:
    # A misspelt column would be dropped silently, so it refuses the file instead.
    extra = sorted(set(names) - set(COLUMNS))
    if extra:
        raise _refuse(f"unknown column: {', '.join(extra)[:200]}. Use: {', '.join(COLUMNS)}")


def _reference(raw: dict[str, Any], fields: dict[str, Any]) -> str:
    given = raw.get("ref")
    if isinstance(given, int) and not isinstance(given, bool):
        given = str(given)
    if given is not None and not isinstance(given, str):
        raise ValidationError("ref must be text")
    if given and given.strip():
        if len(given.strip()) > 72:
            raise ValidationError("ref is longer than 72 characters")
        return f"file:{given.strip()}"
    # No reference: the same title, time and place is the same event.
    key = "|".join(
        (
            fields["title"].lower(),
            fields["event_at"].isoformat(),
            fields["country"],
            fields["currency"],
        )
    )
    return f"auto:{hashlib.sha256(key.encode()).hexdigest()[:32]}"


def run(db: Session, filename: str, data: bytes, user_id: str, *, dry_run: bool) -> dict[str, Any]:
    digest = hashlib.sha256(data).hexdigest()
    rows = _rows(filename, data)
    done = db.scalar(select(NewsImportBatch).where(NewsImportBatch.sha256 == digest))
    checked: list[tuple[int, str, dict[str, Any]]] = []
    errors: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for line, raw in rows:
        try:
            _known(list(raw))
            fields = clean_fields(raw)
            ref = _reference(raw, fields)
            if ref in seen:
                raise ValidationError(f"the same event as line {seen[ref]}")
            seen[ref] = line
            checked.append((line, ref, fields))
        except ValidationError as problem:
            errors.append({"line": line, "message": problem.message})
    if errors:
        raise ValidationError(
            f"{len(errors)} of {len(rows)} rows cannot be read; nothing was imported",
            details={"rows": errors[:ERROR_ROWS]},
        )

    counts = {"created": 0, "changed": 0, "unchanged": 0}
    preview: list[dict[str, Any]] = []
    now = now_utc()
    if done is None:
        # A dry run does the same writes and rolls them back, so its counts cannot differ.
        for line, ref, fields in checked:
            _, action = service.upsert(db, ref, fields, user_id, "import", now)
            db.flush()
            counts[action] += 1
            if len(preview) < PREVIEW_ROWS:
                preview.append({"line": line, "action": action, "title": fields["title"]})
        if dry_run:
            db.rollback()
        else:
            db.add(
                NewsImportBatch(
                    sha256=digest,
                    filename=filename[:200],
                    rows=len(checked),
                    created=counts["created"],
                    changed=counts["changed"],
                    imported_by=user_id,
                    imported_at=now,
                )
            )
            service.commit(db)
    else:
        counts["unchanged"] = len(checked)
    return {
        "dry_run": dry_run,
        "already_imported": done is not None,
        "rows": len(checked),
        **counts,
        "preview": preview,
    }
