"""MT5 bridge routes (docs/29 steps 0 to 2, D112, D113, D115).

`/mt5/bridge/*` is called by the bridge program inside the user's MT5 terminal. It has no app
login: the pairing token in the body identifies one connection (the same idea as the signals
webhook, D96). Everything else needs a login and shows only the user's own connections.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy.orm import Session

from app.api import indicators as indicators_api
from app.api.deps import get_current_user
from app.core.errors import ValidationError
from app.core.time import now_utc
from app.db.base import get_db
from app.db.models import User
from app.mt5 import account_data, bots, history, orders, risk, service, signals, symbols, tlb
from app.mt5 import bars as live_bars
from app.mt5 import engine as bot_engine

router = APIRouter(prefix="/mt5", tags=["mt5"])
log = logging.getLogger(__name__)

Token = Annotated[str, Field(min_length=20, max_length=128)]


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=64)


class CheckIn(BaseModel):
    """Loose on purpose: the bridge may send fields a later version adds. Every value that is
    stored is checked in the service. A part left out (an older bridge) changes nothing."""

    model_config = ConfigDict(extra="ignore")
    token: Token
    bridge_version: str = Field(default="", max_length=32)
    terminal: dict[str, Any]
    account: dict[str, Any]
    quote: dict[str, Any] | None = None
    server_utc_offset_seconds: StrictInt | None = None
    quotes: list[dict[str, Any]] | None = Field(default=None, max_length=symbols.MAX_WATCH)
    positions: list[dict[str, Any]] | None = Field(
        default=None, max_length=account_data.SNAPSHOT_MAX
    )
    orders: list[dict[str, Any]] | None = Field(default=None, max_length=account_data.SNAPSHOT_MAX)
    deals_total: StrictInt | None = None
    trading: dict[str, Any] | None = None


class OrderResultBody(BaseModel):
    """The bridge's report for one order. Idempotent on the id."""

    model_config = ConfigDict(extra="ignore")
    token: Token
    id: str = Field(min_length=1, max_length=64)
    outcome: str = Field(max_length=16)
    retcode: StrictInt = 0
    message: str = Field(default="", max_length=400)
    order_ticket: StrictInt = 0
    deal_ticket: StrictInt = 0
    price: str = Field(default="0", max_length=40)
    volume: str = Field(default="0", max_length=40)
    time_msc: StrictInt = 0


class OrderBody(BaseModel):
    """An order from the app. Money, prices and volumes are strings."""

    model_config = ConfigDict(extra="forbid")
    action: str = Field(max_length=16)
    symbol: str | None = Field(default=None, max_length=64)
    side: str | None = Field(default=None, max_length=4)
    volume: str | None = Field(default=None, max_length=32)
    price: str | None = Field(default=None, max_length=32)
    sl: str | None = Field(default=None, max_length=32)
    tp: str | None = Field(default=None, max_length=32)
    deviation_points: StrictInt | None = None
    position_ticket: StrictInt | None = None
    order_ticket: StrictInt | None = None


class RiskBody(BaseModel):
    """Risk settings. A field left out stays as it is; null resets the daily loss limit to its
    default and the allowed symbols to the watch list."""

    model_config = ConfigDict(extra="forbid")
    max_lots_per_order: str | None = Field(default=None, max_length=32)
    max_total_lots: str | None = Field(default=None, max_length=32)
    max_open_positions: StrictInt | None = None
    daily_loss_limit: str | None = Field(default=None, max_length=32)
    require_stop: StrictBool | None = None
    kill_switch: StrictBool | None = None
    allowed_symbols: list[str] | None = Field(default=None, max_length=200)


class SymbolsChunk(BaseModel):
    model_config = ConfigDict(extra="ignore")
    token: Token
    chunk: StrictInt
    chunks: StrictInt
    symbols: list[dict[str, Any]] = Field(max_length=symbols.CHUNK_MAX)


class HistoryChunk(BaseModel):
    model_config = ConfigDict(extra="ignore")
    token: Token
    request_id: str = Field(min_length=1, max_length=64)
    chunk: StrictInt
    done: StrictBool
    bars: list[dict[str, Any]] = Field(max_length=history.CHUNK_MAX)


class DealsChunk(BaseModel):
    model_config = ConfigDict(extra="ignore")
    token: Token
    deals: list[dict[str, Any]] = Field(max_length=account_data.DEALS_CHUNK_MAX)


class WatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbols: list[str] = Field(max_length=200)


class HistoryRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: str = Field(min_length=1, max_length=3)
    from_: AwareDatetime = Field(alias="from")
    to: AwareDatetime


class LiveBars(BaseModel):
    """Closed bars of a running bot's series, as the bridge sees them close."""

    model_config = ConfigDict(extra="ignore")
    token: Token
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: str = Field(min_length=1, max_length=3)
    bars: list[dict[str, Any]] = Field(max_length=live_bars.LIVE_MAX)


class SizingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: str = Field(max_length=16)
    value: str = Field(max_length=32)


class DeploymentBody(BaseModel):
    """A bot: a pinned strategy version on one symbol and timeframe. Amounts are strings."""

    model_config = ConfigDict(extra="forbid")
    strategy_version_id: str = Field(min_length=1, max_length=64)
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: str = Field(min_length=1, max_length=3)
    sizing: SizingBody
    mode: str = Field(default="approval", max_length=8)
    max_open_positions: StrictInt = 1
    max_trades_per_day: StrictInt | None = None
    daily_loss_limit: str | None = Field(default=None, max_length=32)
    on_stop: str = Field(default="keep", max_length=8)
    label: str = Field(default="", max_length=64)
    # rules: the strategy's entry rules decide. external: outside signals ask (D155).
    signal_source: str = Field(default="rules", max_length=8)


# ------------------------------------------------------------------ connections


@router.get("/connections")
def list_connections(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return {"items": [service.to_public(r) for r in service.list_connections(db, user)]}


@router.post("/connections", status_code=201)
def create_connection(
    body: ConnectionCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The pairing token is in this answer only. Paste it into the bridge's inputs."""
    row, token = service.create_connection(db, user, body.label)
    return {"connection": service.to_public(row), "token": token}


@router.post("/connections/{connection_id}/token")
def rotate_token(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """A new token, shown once. The previous one stops working at once."""
    return {"token": service.rotate_token(db, user, connection_id)}


@router.delete("/connections/{connection_id}", status_code=204)
def delete_connection(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    service.delete_connection(db, user, connection_id)


# ------------------------------------------------------------------ the bridge's calls


def _client(request: Request) -> str:
    return request.client.host if request.client else ""


@router.post("/bridge/check-in")
def check_in(request: Request, body: CheckIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    now = now_utc()
    row = service.check_in(
        db,
        body.token,
        client=_client(request),
        bridge_version=body.bridge_version,
        terminal=body.terminal,
        account=body.account,
        quote=body.quote,
        server_utc_offset_seconds=body.server_utc_offset_seconds,
        quotes=body.quotes,
        positions=body.positions,
        orders=body.orders,
        deals_total=body.deals_total,
        trading=body.trading,
        now=now,
    )
    try:
        bot_engine.tick(db, row, now)
    except Exception:  # a bot problem must not stop the bridge's check-in
        db.rollback()
        log.exception("bot housekeeping failed for connection %s", row.id)
    try:
        bot_engine.enforce_halts(db, row, now_utc())
    except Exception:  # nor may a failed cancel stop it
        db.rollback()
        log.exception("cancelling resting orders failed for connection %s", row.id)
    reply_at = now_utc()  # the time left on an order is counted from now, after the bot tick
    return {
        "ok": True,
        "server_time": now.isoformat(),
        "connection_id": row.id,
        "orders": orders.hand_out(db, row, reply_at),
        "want": service.want(db, row, reply_at),
    }


@router.post("/bridge/order-results")
def bridge_order_result(
    request: Request, body: OrderResultBody, db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The bridge's report for one order, idempotent on the order id."""
    row = service.bridge_row(db, body.token, _client(request))
    service.allow_result(row)
    order, repeat = orders.record_result(db, row, body.model_dump(exclude={"token"}))
    return {"ok": True, "status": order.status, "repeat": repeat}


@router.post("/bridge/symbols")
def bridge_symbols(
    request: Request, body: SymbolsChunk, db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.bridge_row(db, body.token, _client(request))
    done = symbols.receive_chunk(
        db, row, chunk=body.chunk, chunks=body.chunks, symbols=body.symbols, now=now_utc()
    )
    return {"ok": True, **done}


@router.post("/bridge/history")
def bridge_history(
    request: Request, body: HistoryChunk, db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.bridge_row(db, body.token, _client(request))
    result = history.receive_chunk(
        db,
        row,
        request_id=body.request_id,
        chunk=body.chunk,
        done=body.done,
        bars=body.bars,
        now=now_utc(),
    )
    return {"ok": True, **result}


@router.post("/bridge/bars")
def bridge_bars(
    request: Request, body: LiveBars, db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Closed bars of the series running bots watch, sent once as each bar closes."""
    row = service.bridge_row(db, body.token, _client(request))
    done = bot_engine.receive_live_bars(
        db, row, symbol=body.symbol, timeframe=body.timeframe, raw=body.bars, now=now_utc()
    )
    return {"ok": True, **done}


@router.post("/bridge/deals")
def bridge_deals(
    request: Request, body: DealsChunk, db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.bridge_row(db, body.token, _client(request))
    return {"ok": True, **account_data.store_deals(db, row, body.deals)}


# ------------------------------------------------------------------ read-only data for the app

CONNECTION = "/connections/{connection_id}"


@router.get(CONNECTION + "/symbols")
def list_symbols(
    connection_id: str,
    search: str | None = Query(None, max_length=64),
    group: str | None = Query(None, max_length=100),
    active: bool | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return symbols.list_symbols(
        db, row, search=search, group=group, active=active, limit=limit, offset=offset
    )


@router.get(CONNECTION + "/symbols/{name:path}")
def get_symbol(
    connection_id: str,
    name: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return symbols.to_public(symbols.get_symbol(db, row, name))


@router.get(CONNECTION + "/watch")
def get_watch(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return {"symbols": symbols.watch_names(db, row), "max": symbols.MAX_WATCH}


@router.put(CONNECTION + "/watch")
def put_watch(
    connection_id: str,
    body: WatchBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return {"symbols": symbols.set_watch(db, row, body.symbols), "max": symbols.MAX_WATCH}


@router.get(CONNECTION + "/quotes")
def get_quotes(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return {"items": account_data.quotes_public(db, row, now_utc())}


@router.get(CONNECTION + "/positions")
def get_positions(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return account_data.snapshot_public(row, row.positions_json)


@router.get(CONNECTION + "/orders")
def get_orders(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return account_data.snapshot_public(row, row.orders_json)


@router.get(CONNECTION + "/deals")
def get_deals(
    connection_id: str,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return account_data.list_deals(db, row, start=from_, end=to, limit=limit, offset=offset)


@router.post(CONNECTION + "/history-requests", status_code=201)
def create_history_request(
    connection_id: str,
    body: HistoryRequestBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    request = history.create_request(
        db,
        row,
        symbol=body.symbol,
        timeframe=body.timeframe,
        start=body.from_,
        end=body.to,
        now=now_utc(),
    )
    return history.to_public(request)


@router.get(CONNECTION + "/history-requests")
def list_history_requests(
    connection_id: str,
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return {"items": history.list_requests(db, row, now_utc(), limit)}


@router.get(CONNECTION + "/candles")
def get_candles(
    connection_id: str,
    symbol: str = Query(max_length=64),
    timeframe: str = Query(max_length=3),
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
    limit: int = Query(5000, ge=1, le=50000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return history.read_candles(
        db,
        row,
        symbol=symbols.get_symbol(db, row, symbol),
        timeframe=timeframe,
        start=from_,
        end=to,
        limit=limit,
    )


@router.get(CONNECTION + "/series")
def list_series(
    connection_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Symbols with stored bars (the choice a backtest offers), with the timeframes held."""
    row = service.get_connection(db, user, connection_id)
    return {"items": history.list_series(db, row)}


@router.get(CONNECTION + "/indicators")
def get_indicator(
    connection_id: str,
    symbol: str = Query(max_length=64),
    timeframe: str = Query(max_length=3),
    name: indicators_api.IndicatorName = Query(),
    period: indicators_api.PositiveInt = None,
    fast: indicators_api.PositiveInt = None,
    slow: indicators_api.PositiveInt = None,
    signal: indicators_api.PositiveInt = None,
    mult: indicators_api.PositiveInt = None,
    smooth: indicators_api.PositiveInt = None,
    to: AwareDatetime | None = None,
    limit: int = Query(5000, ge=1, le=50000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """An indicator over this connection's stored `fx_mt5` bars. Values come from closed bars at
    or before `to` only, so a replay position never sees a later bar."""
    row = service.get_connection(db, user, connection_id)
    params = indicators_api.checked_params(
        name,
        {
            "period": period,
            "fast": fast,
            "slow": slow,
            "signal": signal,
            "mult": mult,
            "smooth": smooth,
        },
    )
    rows = history.candle_rows(
        db,
        row,
        symbol=symbols.get_symbol(db, row, symbol),
        timeframe=timeframe,
        start=None,
        end=to,
        limit=limit,
    )
    return indicators_api.series_payload(name, timeframe, params, rows)


# ------------------------------------------------------------------ orders and risk (step 2)


@router.get(CONNECTION + "/risk")
def get_risk(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return risk.to_public(db, row)


@router.put(CONNECTION + "/risk")
def put_risk(
    connection_id: str,
    body: RiskBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Change risk settings; the kill switch is one of them. The app's checks are the ones that
    count: the bridge has limits of its own that this cannot raise."""
    row = service.get_connection(db, user, connection_id)
    with orders.connection_lock(db, row):
        return risk.update(db, row, body.model_dump(exclude_unset=True), now_utc())


@router.post(CONNECTION + "/orders", status_code=201)
def create_order(
    connection_id: str,
    body: OrderBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Check an order and queue it. A refused order is stored as `rejected` with the reason and
    the checks that ran, and is never sent."""
    row = service.get_connection(db, user, connection_id)
    request = orders.parse_request(body.model_dump(exclude_none=True))
    order = orders.place(db, row, request)
    return orders.public_many(db, row, [order])[0]


@router.post(CONNECTION + "/close-all", status_code=201)
def close_all(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """One close order per open position, each through the same checks."""
    row = service.get_connection(db, user, connection_id)
    return {"items": orders.public_many(db, row, orders.close_all(db, row))}


@router.get(CONNECTION + "/orders-log")
def list_orders_log(
    connection_id: str,
    status: Annotated[str | None, Query(max_length=10)] = None,
    symbol: Annotated[str | None, Query(max_length=64)] = None,
    action: Annotated[str | None, Query(max_length=16)] = None,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return orders.list_orders(
        db,
        row,
        status=status,
        symbol=symbol,
        action=action,
        start=from_,
        end=to,
        limit=limit,
        offset=offset,
    )


@router.get(CONNECTION + "/orders/{order_id}")
def get_order(
    connection_id: str,
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return orders.get_order(db, row, order_id)


# ------------------------------------------------------------------ Trendline Breaker (D117)

MODEL = CONNECTION + "/models/trendline-breaker"


def _tlb_params(
    swing_length: int,
    retest_bars: int,
    direction: str,
    stop_buffer_ticks: int,
    risk_reward: str,
    max_bars_in_trade: int,
) -> Any:
    return tlb.params_from(
        {
            "swing_length": swing_length,
            "retest_bars": retest_bars,
            "direction": direction,
            "stop_buffer_ticks": stop_buffer_ticks,
            "risk_reward": risk_reward,
            "max_bars_in_trade": max_bars_in_trade,
        }
    )


@router.get(MODEL)
def tlb_overlay(
    connection_id: str,
    symbol: str = Query(max_length=64),
    timeframe: str = Query(max_length=3),
    to: AwareDatetime | None = None,
    from_: AwareDatetime | None = Query(None, alias="from"),
    bars: int = Query(tlb.OVERLAY_BARS, ge=1, le=tlb.OVERLAY_BARS_MAX),
    swing_length: int = Query(5, ge=1, le=100),
    retest_bars: int = Query(20, ge=1, le=1000),
    direction: str = Query("both", max_length=5),
    stop_buffer_ticks: int = Query(0, ge=0, le=100_000),
    risk_reward: str = Query("2", max_length=12),
    max_bars_in_trade: int = Query(0, ge=0, le=100_000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Lines and markers of the Trendline Breaker over closed bars up to `to`. The model runs
    here, on the stored bars, never in the browser; nothing after `to` is read. `from` leaves
    out what happened before it; the model still runs over every bar read."""
    row = service.get_connection(db, user, connection_id)
    params = _tlb_params(
        swing_length, retest_bars, direction, stop_buffer_ticks, risk_reward, max_bars_in_trade
    )
    if timeframe not in history.TIMEFRAMES:
        raise ValidationError(f"timeframe must be one of {', '.join(history.TIMEFRAMES)}")
    sym = symbols.get_symbol(db, row, symbol)
    return tlb.overlay(
        db, row, sym, timeframe=timeframe, params=params, end=to, bars=bars, start=from_
    )


@router.get(MODEL + "/report")
def tlb_report(
    connection_id: str,
    symbol: str = Query(max_length=64),
    timeframe: str = Query(max_length=3),
    from_: AwareDatetime = Query(alias="from"),
    to: AwareDatetime = Query(),
    swing_length: int = Query(5, ge=1, le=100),
    retest_bars: int = Query(20, ge=1, le=1000),
    direction: str = Query("both", max_length=5),
    stop_buffer_ticks: int = Query(0, ge=0, le=100_000),
    risk_reward: str = Query("2", max_length=12),
    max_bars_in_trade: int = Query(0, ge=0, le=100_000),
    target_basis: str = Query("fill", max_length=4),
    max_chase: str | None = Query(None, max_length=12),
    lots: str = Query("0.01", max_length=12),
    commission_per_lot: str = Query("0", max_length=12),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The same trades three ways over stored bars: at the line with no costs (the indicator, not
    achievable live), a market order at the retest close, and a limit order resting at the line."""
    row = service.get_connection(db, user, connection_id)
    params = _tlb_params(
        swing_length, retest_bars, direction, stop_buffer_ticks, risk_reward, max_bars_in_trade
    )
    try:
        size, fee = Decimal(lots), Decimal(commission_per_lot)
        chase = None if max_chase in (None, "") else Decimal(max_chase)
    except ArithmeticError:
        raise ValidationError("lots, commission and max_chase must be numbers") from None
    if timeframe not in history.TIMEFRAMES:
        raise ValidationError(f"timeframe must be one of {', '.join(history.TIMEFRAMES)}")
    sym = symbols.get_symbol(db, row, symbol)
    return tlb.report(
        db,
        row,
        sym,
        timeframe=timeframe,
        start=from_,
        end=to,
        params=params,
        basis=target_basis,
        max_chase=chase,
        lots=size,
        commission_per_lot=fee,
    )


# ------------------------------------------------------------------ strategy bots (step 3)

DEPLOYMENT = CONNECTION + "/deployments/{deployment_id}"


@router.get(CONNECTION + "/deployments")
def list_deployments(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return {
        "items": bots.list_public(db, row, now_utc()),
        "bots_enabled": service.to_public(row)["bots_enabled"],
    }


@router.post(CONNECTION + "/deployments/preview")
def preview_deployment(
    connection_id: str,
    body: DeploymentBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """What a bot with these settings would need and be checked against, without making it.
    A problem is returned as text, not as an error, so the form can show it beside the fields."""
    row = service.get_connection(db, user, connection_id)
    params = bots.parse_params(body.model_dump())
    try:
        _version, _strategy, dsl = bots.load_strategy(db, user, params.strategy_version_id)
        bots.need_demo(row)
        bots.check_symbol(db, row, params)
        bots.check_model_account(dsl, row)
        bots.check_signal_source(dsl, params)
    except (ValidationError, bots.BotConflict) as exc:
        return {"ok": False, "problem": exc.message}
    return {"ok": True, "problem": None, **bots.requirements(db, row, dsl, params)}


@router.post(CONNECTION + "/deployments", status_code=201)
def create_deployment(
    connection_id: str,
    body: DeploymentBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    now = now_utc()
    dep = bots.create(db, user, row, bots.parse_params(body.model_dump()), now)
    return bots.to_public(db, row, dep, now)


@router.get(DEPLOYMENT)
def get_deployment(
    connection_id: str,
    deployment_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    dep = bots.get(db, row, deployment_id)
    return {**bots.to_public(db, row, dep, now_utc()), "events": bots.list_events(db, dep, 30)}


@router.post(DEPLOYMENT + "/start")
def start_deployment(
    connection_id: str,
    deployment_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Load the history the rules need, then run. Also resumes a paused bot."""
    row = service.get_connection(db, user, connection_id)
    now = now_utc()
    dep = bots.start(db, row, bots.get(db, row, deployment_id), now)
    return bots.to_public(db, row, dep, now)


@router.post(DEPLOYMENT + "/pause")
def pause_deployment(
    connection_id: str,
    deployment_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    now = now_utc()
    dep = bots.pause(db, bots.get(db, row, deployment_id), now)
    return bots.to_public(db, row, dep, now)


@router.post(DEPLOYMENT + "/stop")
def stop_deployment(
    connection_id: str,
    deployment_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    now = now_utc()
    dep = bots.get(db, row, deployment_id)
    closing = bots.stop(db, row, dep, now)
    return {
        "deployment": bots.to_public(db, row, dep, now),
        "close_orders": orders.public_many(db, row, closing),
    }


@router.delete(DEPLOYMENT, status_code=204)
def delete_deployment(
    connection_id: str,
    deployment_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    row = service.get_connection(db, user, connection_id)
    bots.remove(db, bots.get(db, row, deployment_id))


@router.get(DEPLOYMENT + "/decisions")
def list_decisions(
    connection_id: str,
    deployment_id: str,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return bots.list_decisions(db, bots.get(db, row, deployment_id), limit=limit, offset=offset)


@router.get(DEPLOYMENT + "/signals")
def list_deployment_signals(
    connection_id: str,
    deployment_id: str,
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The outside signals a bot received and what became of each (D155)."""
    row = service.get_connection(db, user, connection_id)
    dep = bots.get(db, row, deployment_id)
    return {"items": signals.list_public(db, dep, limit), "enabled": signals.enabled()}


@router.get(DEPLOYMENT + "/orders")
def list_deployment_orders(
    connection_id: str,
    deployment_id: str,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.get_connection(db, user, connection_id)
    return bots.list_orders(db, row, bots.get(db, row, deployment_id), limit=limit, offset=offset)


@router.get(DEPLOYMENT + "/results")
def deployment_results(
    connection_id: str,
    deployment_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Trades, win rate, profit, largest loss, swap and commission, from the stored deals."""
    row = service.get_connection(db, user, connection_id)
    return bots.results(db, row, bots.get(db, row, deployment_id), now_utc())


@router.get("/approvals")
def list_approvals(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Bot orders waiting for the owner, on every connection, for the banner in the app."""
    return {"items": bot_engine.list_waiting(db, user, now_utc())}


@router.post("/approvals/{approval_id}/approve")
def approve_order(
    approval_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return bot_engine.approve(db, user, approval_id, now_utc())


@router.post("/approvals/{approval_id}/reject")
def reject_order(
    approval_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return bot_engine.reject(db, user, approval_id, now_utc())
