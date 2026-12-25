"""The live connection of the Indian order-flow screens (docs/indian-orderflow/13). The gold
connection's rules (sign-in in the first message, same site, limits), and for owners only."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, WebSocket
from pydantic import BaseModel, Field, TypeAdapter

from app.api.orderflow_ws import AuthMessage, Screens, serve
from app.db.models import ROLE_OWNER
from app.india_orderflow.collector import Collector
from app.india_orderflow.service import get_service
from app.india_orderflow.stream import (
    MAX_HALF,
    DomRequest,
    DomStream,
    HeatmapRequest,
    HeatmapStream,
    RowSize,
    Stream,
)

router = APIRouter(prefix="/india-orderflow", tags=["indian order flow"])


class DomParams(BaseModel):
    row: RowSize = 1
    half: int = Field(default=15, ge=5, le=MAX_HALF)


class HeatmapParams(BaseModel):
    row: RowSize = 1
    minutes: Literal[5, 15, 30, 60] = 15


class _Subscribe(BaseModel):
    type: Literal["subscribe"]
    instrument_id: str = Field(min_length=1, max_length=80)


class DomSubscribe(_Subscribe):
    channel: Literal["dom"]
    params: DomParams = Field(default_factory=DomParams)


class HeatmapSubscribe(_Subscribe):
    channel: Literal["heatmap"]
    params: HeatmapParams = Field(default_factory=HeatmapParams)


SubscribeMessage = DomSubscribe | HeatmapSubscribe
Message = TypeAdapter[AuthMessage | SubscribeMessage](
    Annotated[
        AuthMessage | Annotated[SubscribeMessage, Field(discriminator="channel")],
        Field(discriminator="type"),
    ]
)


def _stream(message: SubscribeMessage, user: str) -> Stream:
    params, contract = message.params, message.instrument_id

    def running() -> Collector | None:
        return get_service().collector_for(user)

    if isinstance(params, HeatmapParams):
        return HeatmapStream(HeatmapRequest(contract, params.row, params.minutes), running)
    return DomStream(DomRequest(contract, params.row, params.half), running)


@router.websocket("/ws")
async def india_orderflow_socket(socket: WebSocket) -> None:
    await serve(socket, Screens(Message, _stream, role=ROLE_OWNER))
