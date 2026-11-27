"""Paper trading API (M6, docs/05). Thin routers over `app.paper.service`; reads are
owner-scoped (404 otherwise)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.errors import ValidationError
from app.core.time import as_utc, now_utc, to_ist
from app.db.base import get_db
from app.db.models import (
    Account,
    CashLedger,
    Execution,
    Instrument,
    Order,
    OrderEvent,
    PaperDeployment,
    RiskEvent,
    User,
)
from app.paper import service
from app.paper.summary import MODES, summarize_user

router = APIRouter(tags=["paper"])


class AccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    # Strings, not numbers: money must never pass through float.
    capital: str = Field(default="100000", pattern=r"^\d{1,15}(\.\d{1,2})?$")


class RiskProfileBody(BaseModel):
    expected_version: int = Field(ge=1)
    max_order_qty: int = Field(ge=1, le=1_000_000)
    max_notional: Decimal = Field(gt=0, le=Decimal("1000000000000"))
    max_open_positions: int = Field(ge=1, le=100)
    # Optional: left out, the value is kept. max_trade_loss 0 = no per-trade limit (D100).
    max_trade_loss: Decimal | None = Field(default=None, ge=0, le=Decimal("1000000000000"))
    max_daily_loss: Decimal | None = Field(default=None, gt=0, le=Decimal("1000000000000"))


class KillSwitchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class DeploymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str
    strategy_version_id: str
    instrument_id: str
    from_ts: AwareDatetime
    slippage_bps: str = Field(default="5", pattern=r"^\d{1,3}(\.\d{1,4})?$")
    contract_mode: str = "specific"
    lots: int | None = Field(default=None, ge=1, le=100000)
    mode: Literal["paper", "paper-live"] = "paper"
    signal_source: Literal["rules", "external"] = "rules"


class DeploymentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def _iso(value: Any) -> str | None:
    return None if value is None else as_utc(value).isoformat()


def _account_out(account: Account) -> dict[str, Any]:
    return {
        "id": account.id,
        "name": account.name,
        "mode": account.mode,
        "base_currency": account.base_currency,
        "capital": str(account.capital_allocation),
        "created_at": _iso(account.created_at),
    }


def _instrument_out(db: Session, instrument_ids: set[str]) -> dict[str, dict[str, Any]]:
    """Display fields for the instruments a response mentions, in one query."""
    if not instrument_ids:
        return {}
    rows = db.scalars(select(Instrument).where(Instrument.id.in_(instrument_ids))).all()
    return {row.id: service.instrument_display(row) for row in rows}


def _deployment_out(
    dep: PaperDeployment, instruments: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    state = dep.engine_state_json or {}
    position = state.get("position")
    pending = state.get("pending")
    return {
        "id": dep.id,
        "account_id": dep.account_id,
        "strategy_version_id": dep.strategy_version_id,
        "instrument_id": dep.instrument_id,
        "instrument": (instruments or {}).get(dep.instrument_id),
        "mode": dep.mode,
        "timeframe": dep.timeframe,
        "from_ts": _iso(dep.from_ts),
        "slippage_bps": str(dep.slippage_bps),
        "cost_model_id": dep.cost_model_id,
        "contract_mode": dep.contract_mode,
        "signal_source": dep.signal_source,
        "signal_webhook_enabled": dep.signal_token_hash is not None,
        "lots": dep.lots_override,
        "rates_status": "RATES_TO_REVIEW" if dep.cost_model_id == "in_fno_v1" else None,
        "enabled": dep.enabled,
        "cursor_ts": state.get("cursor_ts"),
        "pending": pending["kind"] if pending else None,
        "has_position": position is not None,
        "data_halt_ts": state.get("data_halt_ts"),
        "blocked_days": state.get("blocked_days", []),
        "realized_by_day": state.get("realized_by_day", {}),
        "created_at": _iso(dep.created_at),
    }


def _order_out(
    order: Order, instruments: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    return {
        "id": order.id,
        "account_id": order.account_id,
        "deployment_id": order.deployment_id,
        "instrument_id": order.instrument_id,
        "instrument": (instruments or {}).get(order.instrument_id),
        "mode": order.mode,
        "side": order.side,
        "order_type": order.order_type,
        "qty": order.qty,
        "ref_price": None if order.ref_price is None else str(order.ref_price),
        "status": order.status,
        "reason": order.reason,
        "decided_ts": _iso(order.decided_ts),
    }


def _ledger_out(row: CashLedger) -> dict[str, Any]:
    return {
        "seq": row.seq,
        "entry_type": row.entry_type,
        "amount": str(row.amount),
        "balance_after": str(row.balance_after),
        "ref_order_id": row.ref_order_id,
        "ts_utc": _iso(row.ts_utc),
    }


def _risk_out(row: RiskEvent) -> dict[str, Any]:
    return {
        "seq": row.seq,
        "deployment_id": row.deployment_id,
        "order_id": row.order_id,
        "rule": row.rule,
        "decision": row.decision,
        "reason": row.reason,
        "ts_utc": _iso(row.ts_utc),
    }


@router.get("/paper/summary")
def daily_summary(
    day: date | None = None,
    mode: str = "paper-live",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Per account for one IST day: trades, P&L, costs, drawdown, risk events and data gaps."""
    if mode not in MODES:
        raise ValidationError("mode must be paper-live, paper or all", details={"mode": mode})
    now = now_utc()
    chosen = day if day is not None else to_ist(now).date()
    items = summarize_user(db, user.id, chosen, mode, now)
    return {"day": chosen.isoformat(), "mode": mode, "accounts": [s.to_json() for s in items]}


@router.post("/paper/accounts")
def create_account(
    body: AccountCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    account = service.create_account(db, user, name=body.name, capital=Decimal(body.capital))
    return _account_out(account)


@router.get("/paper/accounts")
def list_accounts(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    return [_account_out(a) for a in service.list_accounts(db, user)]


@router.get("/paper/accounts/{account_id}")
def get_account(
    account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return service.account_view(db, user, account_id)


@router.post("/paper/accounts/{account_id}/kill-switch")
def set_kill_switch(
    account_id: str,
    body: KillSwitchBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = service.set_kill_switch(db, user, account_id, body.enabled)
    return {
        "account_id": account_id,
        "kill_switch": profile.kill_switch,
        "version": profile.version,
    }


@router.patch("/paper/accounts/{account_id}/risk-profile")
def patch_risk_profile(
    account_id: str,
    body: RiskProfileBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = service.update_risk_profile(
        db,
        user,
        account_id,
        expected_version=body.expected_version,
        max_order_qty=body.max_order_qty,
        max_notional=body.max_notional,
        max_open_positions=body.max_open_positions,
        max_trade_loss=body.max_trade_loss,
        max_daily_loss=body.max_daily_loss,
    )
    return {
        "account_id": account_id,
        "risk_profile": {
            "max_order_qty": profile.max_order_qty,
            "max_notional": str(profile.max_notional),
            "max_open_positions": profile.max_open_positions,
            "max_trade_loss": str(profile.max_trade_loss),
            "max_daily_loss": str(profile.max_daily_loss),
            "version": profile.version,
        },
    }


@router.get("/paper/accounts/{account_id}/reconciliation")
def get_reconciliation(
    account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return service.reconcile_account(db, user, account_id)


@router.get("/paper/accounts/{account_id}/ledger")
def get_ledger(
    account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    return [_ledger_out(r) for r in service.list_ledger(db, user, account_id)]


@router.get("/paper/accounts/{account_id}/orders")
def get_orders(
    account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    orders = service.list_orders(db, user, account_id)
    instruments = _instrument_out(db, {o.instrument_id for o in orders})
    return [_order_out(o, instruments) for o in orders]


@router.get("/paper/accounts/{account_id}/trades")
def get_trades(
    account_id: str,
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    limit: int = Query(default=500, ge=1, le=2000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Closed trades (newest exit first) for the Journal. `from` is inclusive and `to` exclusive,
    both on the exit time; a time without an offset is read as UTC."""
    result = service.closed_trades(db, user, account_id, from_ts=from_ts, to_ts=to_ts, limit=limit)
    ids = {t.instrument_id for t in result["trades"]} | {o.instrument_id for o in result["open"]}
    instruments = _instrument_out(db, ids)
    return {
        "items": [
            {
                "id": t.id,
                "instrument_id": t.instrument_id,
                "instrument": instruments.get(t.instrument_id),
                "deployment_id": t.deployment_id,
                "direction": t.direction,
                "qty": t.qty,
                "entry_order_id": t.entry_order_id,
                "entry_ts": _iso(t.entry_ts),
                "entry_price": str(t.entry_price),
                "exit_order_id": t.exit_order_id,
                "exit_ts": _iso(t.exit_ts),
                "exit_price": str(t.exit_price),
                "exit_day_ist": to_ist(t.exit_ts).date().isoformat(),
                "gross": str(t.gross),
                "costs": str(t.costs),
                "net": str(t.net),
                "exit_reason": t.exit_reason,
            }
            for t in result["trades"]
        ],
        "total": result["total"],
        "truncated": result["truncated"],
        "open": [
            {
                "instrument_id": o.instrument_id,
                "instrument": instruments.get(o.instrument_id),
                "deployment_id": o.deployment_id,
                "direction": o.direction,
                "qty": o.qty,
                "entry_ts": _iso(o.entry_ts),
                "entry_price": str(o.entry_price),
            }
            for o in result["open"]
        ],
    }


@router.get("/paper/accounts/{account_id}/risk-events")
def get_risk_events(
    account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    return [_risk_out(r) for r in service.list_risk_events(db, user, account_id)]


@router.get("/paper/accounts/{account_id}/deployments")
def get_deployments(
    account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    deployments = service.list_deployments(db, user, account_id)
    instruments = _instrument_out(db, {d.instrument_id for d in deployments})
    return [_deployment_out(d, instruments) for d in deployments]


@router.post("/paper/deployments")
def create_deployment(
    body: DeploymentCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    dep = service.create_deployment(
        db,
        user,
        account_id=body.account_id,
        strategy_version_id=body.strategy_version_id,
        instrument_id=body.instrument_id,
        from_ts=body.from_ts,
        slippage_bps=Decimal(body.slippage_bps),
        contract_mode=body.contract_mode,
        lots=body.lots,
        mode=body.mode,
        signal_source=body.signal_source,
    )
    return _deployment_out(dep, _instrument_out(db, {dep.instrument_id}))


@router.patch("/paper/deployments/{deployment_id}")
def patch_deployment(
    deployment_id: str,
    body: DeploymentPatch,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dep = service.set_deployment_enabled(db, user, deployment_id, body.enabled)
    return _deployment_out(dep, _instrument_out(db, {dep.instrument_id}))


@router.post("/paper/deployments/{deployment_id}/step")
def step_deployment(
    deployment_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return service.step_deployment(db, user, deployment_id)


@router.get("/paper/orders/{order_id}")
def get_order(
    order_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    detail = service.order_detail(db, user, order_id)
    order: Order = detail["order"]
    events: list[OrderEvent] = detail["events"]
    executions: list[Execution] = detail["executions"]
    return {
        **_order_out(order, _instrument_out(db, {order.instrument_id})),
        "events": [
            {
                "seq": e.seq,
                "event_type": e.event_type,
                "payload": e.payload_json,
                "ts_utc": _iso(e.ts_utc),
            }
            for e in events
        ],
        "executions": [
            {
                "seq": x.seq,
                "side": x.side,
                "qty": x.qty,
                "price": str(x.price),
                "fee": str(x.fee),
                "ts_utc": _iso(x.ts_utc),
            }
            for x in executions
        ],
    }
