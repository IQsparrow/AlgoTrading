"""FastAPI application entrypoint (Phase 1 foundation)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    ai,
    alerts,
    auth,
    backtest_sweeps,
    backtests,
    broker,
    brokers,
    candles,
    data,
    fno,
    fx,
    health,
    home,
    india_orderflow,
    india_orderflow_ws,
    indicators,
    instruments,
    live,
    market,
    mt5,
    news,
    orderflow,
    orderflow_analysis,
    orderflow_feed,
    orderflow_history,
    orderflow_paper,
    orderflow_profile,
    orderflow_replay,
    orderflow_strategy,
    orderflow_walls,
    orderflow_ws,
    paper,
    rates,
    signal_models,
    signals,
    strategies,
    strategy_import,
    system,
    telegram,
    users,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging, set_correlation_id
from app.core.production_guard import assert_production_ready, is_production
from app.india_orderflow.service import get_service as get_india_flow_service
from app.orderflow.replay import replays
from app.orderflow.service import get_service as get_orderflow_service

settings = get_settings()
configure_logging(logging.DEBUG if settings.debug else logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Start the Flattrade feed and the live runner only when LIVE_RUNNER_ENABLED is set (D80),
    the Telegram reader only when TELEGRAM_READER_ENABLED is set (D107), and the daily contract-file
    refresh unless FNO_MASTER_REFRESH_ENABLED is off (D119)."""
    if is_production(settings):
        from app.db.base import SessionLocal

        assert_production_ready(settings, SessionLocal)
    _load_rates()
    if settings.mt5_bots_enabled:
        _recover_bots()
    stop = asyncio.Event()
    tasks: list[asyncio.Task[Any]] = []
    release: list[Callable[[], None]] = []
    if settings.live_runner_enabled:
        from app.brokers import service as broker_connections
        from app.db.base import SessionLocal as LiveSession
        from app.live.runtime import get_runtime, run_feed_supervisor

        with LiveSession() as live_db:
            broker_connections.refresh_live(live_db)  # the saved live connection, else .env (D90)
        runtime = get_runtime()
        tasks.append(asyncio.create_task(run_feed_supervisor(stop)))
        tasks.append(asyncio.create_task(runtime.runner.run_forever(stop)))
        release.append(runtime.runner.release_lock)
    elif settings.live_feed_enabled:
        from app.brokers import service as broker_connections
        from app.db.base import SessionLocal as LiveSession
        from app.live.runtime import run_feed_supervisor

        with LiveSession() as live_db:
            broker_connections.refresh_live(live_db)
        tasks.append(asyncio.create_task(run_feed_supervisor(stop)))
    if settings.fno_master_refresh_enabled:  # D119: public contract files, no broker login
        from app.db.base import SessionLocal as MasterSession
        from app.fno import master_files

        tasks.append(asyncio.create_task(master_files.run_daily(stop, MasterSession)))
    if settings.telegram_reader_enabled:  # D107: off by default; reads chats, never trades
        from app.telegram.poller import get_poller

        poller = get_poller()
        tasks.append(
            asyncio.create_task(poller.run_forever(stop, float(settings.telegram_poll_seconds)))
        )
        release.append(poller.release_lock)
    if settings.login_reminder_enabled:
        from app.live.login_reminder import run_login_reminder

        tasks.append(asyncio.create_task(run_login_reminder(stop, settings)))
    if settings.orderflow_enabled:
        await _resume_orderflow()
        tasks.append(asyncio.create_task(_clean_orderflow(stop)))
    if settings.indian_orderflow_enabled:
        await _resume_india_orderflow()
    try:
        yield
    finally:
        stop.set()
        # The OrderFlow feed and its recording, if the owner started them.
        replays.close_all()
        orderflow_service = get_orderflow_service()
        orderflow_service.backtests.close()
        await orderflow_service.stop("the server was stopped")
        await orderflow_service.paper.flush()
        await get_india_flow_service().stop()
        await asyncio.gather(*tasks, return_exceptions=True)
        for unlock in release:
            unlock()


async def _resume_orderflow() -> None:
    """Close recordings a stopped server left open, then start the OrderFlow feed again if the
    owner left it running (OF-202). Public data only."""
    from sqlalchemy.exc import SQLAlchemyError

    from app.db.base import SessionLocal
    from app.orderflow import preference
    from app.orderflow.alerts import Rules
    from app.orderflow.recorder import Limits, recover
    from app.orderflow.service import ADAPTERS
    from app.orderflow.strategy_alert import watched

    service = get_orderflow_service()
    try:
        with SessionLocal() as db:
            wanted = preference.load(db)
            service.recording = preference.load_recording(db)
            service.alerts.rules = Rules.read(preference.load_alerts(db))
            service.paper.resume(db)
            version_id = preference.load_strategy(db)
            if version_id is not None:
                try:
                    service.strategy.watch(watched(db, version_id))
                except (LookupError, ValueError, AppError):
                    logging.getLogger(__name__).warning("the watched strategy cannot be checked")
        await asyncio.to_thread(recover, SessionLocal, Limits.of(settings).folder)
    except SQLAlchemyError:
        logging.getLogger(__name__).warning("OrderFlow not resumed; the database is not ready")
        return
    if wanted is not None and wanted[0] in ADAPTERS:
        await service.start(*wanted)


async def _resume_india_orderflow() -> None:
    """Start the Indian order-flow feed again if the owner left it running."""
    from sqlalchemy.exc import SQLAlchemyError

    from app.db.base import SessionLocal
    from app.india_orderflow import preference
    from app.india_orderflow.service import SOURCES

    try:
        with SessionLocal() as db:
            wanted = preference.load(db)
    except SQLAlchemyError:
        logging.getLogger(__name__).warning("Indian order flow not resumed: no database yet")
        return
    if wanted is not None and wanted[0] in SOURCES:
        await get_india_flow_service().start(*wanted)


async def _clean_orderflow(stop: asyncio.Event) -> None:
    """Delete OrderFlow recordings past their time: a minute after the start, then every hour."""
    from app.core.time import now_utc
    from app.db.base import SessionLocal
    from app.orderflow.recorder import Keep, Limits, purge

    wait = 60.0
    while True:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), wait)
        if stop.is_set():
            return
        try:
            folder = Limits.of(settings).folder
            await asyncio.to_thread(purge, SessionLocal, folder, Keep.of(settings), now_utc())
        except Exception:  # tried again in an hour
            logging.getLogger(__name__).exception("OrderFlow clean-up failed")
        wait = 3600.0


def _recover_bots() -> None:
    """Note the restart on every MT5 bot that was running (D116). Their state is read from the
    stored orders and the terminal's position list, so nothing has to be rebuilt in memory."""
    from sqlalchemy.exc import SQLAlchemyError

    from app.core.time import now_utc
    from app.db.base import SessionLocal
    from app.mt5 import engine as bot_engine

    log = logging.getLogger(__name__)
    try:
        log.info(
            "MT5 bots recovered after a restart: %d", bot_engine.recover(SessionLocal, now_utc())
        )
    except SQLAlchemyError:
        log.warning("MT5 bots not recovered; the database is not ready")


def _load_rates() -> None:
    """Put the owner's active rate set and holiday calendar in force (D97, D102).

    A database that is not ready yet (first start before migrations) leaves the built-in rates
    and an empty calendar in place."""
    from sqlalchemy.exc import SQLAlchemyError

    from app.api.market import load_holidays_from_db
    from app.db.base import SessionLocal
    from app.fno import rate_sets

    try:
        with SessionLocal() as db:
            rate_sets.load_active(db)
            load_holidays_from_db(db)
    except SQLAlchemyError:
        logging.getLogger(__name__).warning(
            "rate sets and holidays not loaded; using built-in rates and no holidays"
        )


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten for production
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def correlation_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    set_correlation_id(request.headers.get("x-correlation-id"))
    return await call_next(request)


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.http_status, content={"error": exc.to_model().model_dump()})


BRIDGE_PATH = "/api/v1/mt5/bridge/"


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError) -> Response:
    """A bad body sent to the bridge's routes is answered with where it is wrong and nothing
    else: the default answer repeats the input, and the input carries the pairing token."""
    if not request.url.path.startswith(BRIDGE_PATH):
        return await request_validation_exception_handler(request, exc)
    fields = [
        ".".join(str(part) for part in err.get("loc", ())[:6])[:80] for err in exc.errors()[:20]
    ]
    error = {
        "code": "VALIDATION_ERROR",
        "message": "the request body is not valid",
        "details": {"fields": fields},
    }
    return JSONResponse(status_code=422, content={"error": error})


app.include_router(health.router)
app.include_router(home.router, prefix="/api/v1")
app.include_router(news.router, prefix="/api/v1")
app.include_router(ai.router, prefix="/api/v1")
app.include_router(alerts.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(instruments.router, prefix="/api/v1")
app.include_router(candles.router, prefix="/api/v1")
app.include_router(indicators.router, prefix="/api/v1")
app.include_router(signal_models.router, prefix="/api/v1")
app.include_router(data.router, prefix="/api/v1")
app.include_router(live.router, prefix="/api/v1")
app.include_router(market.router, prefix="/api/v1")
app.include_router(india_orderflow.router, prefix="/api/v1")
app.include_router(india_orderflow_ws.router, prefix="/api/v1")
app.include_router(orderflow.router, prefix="/api/v1")
app.include_router(orderflow_analysis.router, prefix="/api/v1")
app.include_router(orderflow_feed.router, prefix="/api/v1")
app.include_router(orderflow_history.router, prefix="/api/v1")
app.include_router(orderflow_paper.router, prefix="/api/v1")
app.include_router(orderflow_replay.router, prefix="/api/v1")
app.include_router(orderflow_profile.router, prefix="/api/v1")
app.include_router(orderflow_walls.router, prefix="/api/v1")
app.include_router(orderflow_strategy.router, prefix="/api/v1")
app.include_router(orderflow_ws.router, prefix="/api/v1")
app.include_router(mt5.router, prefix="/api/v1")
app.include_router(strategies.router, prefix="/api/v1")
app.include_router(strategy_import.router, prefix="/api/v1")
# Before the backtest router: "/backtests/sweeps" must not be read as a run id (D108).
app.include_router(backtest_sweeps.router, prefix="/api/v1")
app.include_router(backtests.router, prefix="/api/v1")
app.include_router(paper.router, prefix="/api/v1")
app.include_router(rates.router, prefix="/api/v1")
app.include_router(signals.router, prefix="/api/v1")
app.include_router(fno.router, prefix="/api/v1")
app.include_router(fx.router, prefix="/api/v1")
app.include_router(broker.router, prefix="/api/v1")
app.include_router(brokers.router, prefix="/api/v1")
app.include_router(system.router, prefix="/api/v1")
app.include_router(telegram.router, prefix="/api/v1")
app.include_router(users.router, prefix="/api/v1")


@app.get("/")
def root() -> dict[str, Any]:
    return {"app": settings.app_name, "phase": "1", "mode": "paper-only"}
