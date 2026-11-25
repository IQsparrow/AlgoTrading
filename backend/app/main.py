"""FastAPI application entrypoint (Phase 1 foundation)."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    auth,
    backtests,
    candles,
    data,
    fno,
    health,
    indicators,
    instruments,
    live,
    paper,
    strategies,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging, set_correlation_id

settings = get_settings()
configure_logging(logging.DEBUG if settings.debug else logging.INFO)

app = FastAPI(title=settings.app_name, version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten for production
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def correlation_middleware(request: Request, call_next):
    set_correlation_id(request.headers.get("x-correlation-id"))
    return await call_next(request)


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.http_status, content={"error": exc.to_model().model_dump()})


app.include_router(health.router)
app.include_router(auth.router, prefix="/api/v1")
app.include_router(instruments.router, prefix="/api/v1")
app.include_router(candles.router, prefix="/api/v1")
app.include_router(indicators.router, prefix="/api/v1")
app.include_router(data.router, prefix="/api/v1")
app.include_router(live.router, prefix="/api/v1")
app.include_router(strategies.router, prefix="/api/v1")
app.include_router(backtests.router, prefix="/api/v1")
app.include_router(paper.router, prefix="/api/v1")
app.include_router(fno.router, prefix="/api/v1")


@app.get("/")
def root() -> dict:
    return {"app": settings.app_name, "phase": "1", "mode": "paper-only"}
