"""Health + readiness endpoints (docs/15 B.9)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from sqlalchemy import text

from app.db.base import get_engine

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok"}


@router.get("/ready")
def ready() -> dict[str, Any]:
    checks: dict[str, bool | str] = {"db": False}
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["db"] = True
    except Exception:  # noqa: BLE001
        checks["db"] = False
    checks["status"] = "ok" if all(v for k, v in checks.items() if k != "status") else "degraded"
    return checks
