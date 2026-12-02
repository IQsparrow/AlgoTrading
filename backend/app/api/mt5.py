"""MT5 bridge routes (docs/29 steps 0 and 1, D112, D113).

`/mt5/bridge/*` is called by the bridge program inside the user's MT5 terminal. It has no app
login: the pairing token in the body identifies one connection (the same idea as the signals
webhook, D96). Everything else needs a login and shows only the user's own connections.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy.orm import Session

from app.api import indicators as indicators_api
from app.api.deps import get_current_user
from app.core.time import now_utc
from app.db.base import get_db
from app.db.models import User
from app.mt5 import account_data, history, service, symbols

router = APIRouter(prefix="/mt5", tags=["mt5"])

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


@router.post("/bridge/check-in")
def check_in(body: CheckIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    now = now_utc()
    row = service.check_in(
        db,
        body.token,
        bridge_version=body.bridge_version,
        terminal=body.terminal,
        account=body.account,
        quote=body.quote,
        server_utc_offset_seconds=body.server_utc_offset_seconds,
        quotes=body.quotes,
        positions=body.positions,
        orders=body.orders,
        deals_total=body.deals_total,
        now=now,
    )
    return {
        "ok": True,
        "server_time": now.isoformat(),
        "connection_id": row.id,
        "orders": [],  # this step never sends an order
        "want": service.want(db, row, now),
    }


@router.post("/bridge/symbols")
def bridge_symbols(body: SymbolsChunk, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = service.bridge_row(db, body.token)
    done = symbols.receive_chunk(
        db, row, chunk=body.chunk, chunks=body.chunks, symbols=body.symbols, now=now_utc()
    )
    return {"ok": True, **done}


@router.post("/bridge/history")
def bridge_history(body: HistoryChunk, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = service.bridge_row(db, body.token)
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


@router.post("/bridge/deals")
def bridge_deals(body: DealsChunk, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = service.bridge_row(db, body.token)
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
