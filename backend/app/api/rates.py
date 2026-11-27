"""Charge and margin rates (D97): anyone signed in can read them; the owner manages rate sets."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.db.base import get_db
from app.db.models import User
from app.fno import rate_sets, rates

router = APIRouter(tags=["rates"])


class RateSetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=64)
    values: dict[str, Any] = Field(default_factory=dict)
    rates_as_of: date
    note: str = Field(default="", max_length=500)


class RateSetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str | None = Field(default=None, min_length=1, max_length=64)
    values: dict[str, Any] | None = None
    rates_as_of: date | None = None
    note: str | None = Field(default=None, max_length=500)


class Activate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviewed: bool = False


def _fields(pairs: tuple[tuple[str, str], ...], kind: str, group: str) -> list[dict[str, str]]:
    return [{"key": key, "label": label, "kind": kind, "group": group} for key, label in pairs]


@router.get("/rates")
def current_rates(user: User = Depends(get_current_user)) -> dict[str, Any]:
    """The rates in force, the built-in ones, and a description of every editable field."""
    del user
    return {
        **rates.rates_meta(),
        "values": rates.editable_values(),
        "builtin_values": rates.builtin_values(),
        "fields": [
            *_fields(rates.AMOUNT_KEYS, "amount", "fno"),
            *_fields(rates.FRACTION_KEYS, "fraction", "fno"),
            *_fields(rates.EQUITY_AMOUNT_KEYS, "amount", "equity_intraday"),
            *_fields(rates.EQUITY_FRACTION_KEYS, "fraction", "equity_intraday"),
            {
                "key": "margin_pct",
                "label": "Margin as a fraction of notional, per underlying (DEFAULT is required)",
                "kind": "fraction_map",
                "group": "margin",
            },
        ],
    }


@router.get("/rate-sets")
def list_rate_sets(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    del user
    return {"items": [rate_sets.to_public(r) for r in rate_sets.list_sets(db)]}


@router.post("/rate-sets", status_code=201)
def create_rate_set(
    body: RateSetCreate, owner: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = rate_sets.create_draft(
        db,
        owner,
        label=body.label,
        values=body.values,
        rates_as_of=body.rates_as_of,
        note=body.note,
    )
    return rate_sets.to_public(row)


@router.patch("/rate-sets/{set_id}")
def update_rate_set(
    set_id: str,
    body: RateSetUpdate,
    owner: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    del owner
    row = rate_sets.update_draft(
        db,
        set_id,
        label=body.label,
        values=body.values,
        rates_as_of=body.rates_as_of,
        note=body.note,
    )
    return rate_sets.to_public(row)


@router.delete("/rate-sets/{set_id}", status_code=204)
def delete_rate_set(
    set_id: str, owner: User = Depends(require_owner), db: Session = Depends(get_db)
) -> None:
    del owner
    rate_sets.delete_draft(db, set_id)


@router.post("/rate-sets/{set_id}/activate")
def activate_rate_set(
    set_id: str,
    body: Activate,
    owner: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    del owner
    return rate_sets.to_public(rate_sets.activate(db, set_id, reviewed=body.reviewed))


@router.post("/rate-sets/use-builtin")
def use_builtin_rates(
    owner: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    del owner
    rate_sets.use_builtin(db)
    return rates.rates_meta()
