"""Browser walk harness for the live panel with fake ticks. Dev only; never calls Flattrade.

It starts its own feed and runner in this process, against a disposable database:
- the socket is a scripted tick source (it answers subscribe and unsubscribe frames);
- the clock is a simulated IST session that runs WALK_SPEED times real time (default 60);
- the REST fallback and the scrip-master download are off;
- LIVE_RUNNER_ENABLED is not changed (the app's own runner stays off); this process owns the loop.

Every frame the feed sends is appended to WIRE_LOG. Pause the ticks with `touch /tmp/walk_pause`
and resume with `rm /tmp/walk_pause`.

  WALK_FAKE_ONLY=1 DATABASE_URL=postgresql+psycopg://algo:algo@127.0.0.1:5433/algo_walk \
      python -m scripts.live_fake_walk --port 8001
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "fno"
FIXTURE = FIXTURE_DIR / "scrip_master_sample.csv"
PAUSE_FILE = Path("/tmp/walk_pause")
WIRE_LOG = Path("/tmp/walk_wire.log")
SIM_START_IST = datetime(2026, 11, 26, 10, 0)
SPEED = int(os.environ.get("WALK_SPEED", "60"))  # simulated seconds per real second
TICK_SECONDS = 0.05  # real seconds between frames; each token gets one every ~0.1 s
START_PRICE = {"26000": 23400.0, "35001": 23450.0}  # NIFTY index; NIFTY 26DEC FUT (walk contract)
WALK_DSL = {
    "dsl_schema_version": "1.0",
    "meta": {"name": "walk always"},
    "context": {"timeframe": "5m"},
    "indicators": [],
    "entry": {
        "type": "group",
        "op": "AND",
        "conditions": [{"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}],
    },
    "exit": {
        "type": "group",
        "op": "AND",
        "conditions": [
            {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
        ],
    },
    "risk": {
        "position_sizing": {"method": "fixed_qty", "value": "50"},
        "stop_loss": {"method": "percent", "value": "5"},
        "trailing_stop": {"enabled": False},
    },
}


def _guard() -> None:
    if os.environ.get("WALK_FAKE_ONLY") != "1":
        raise SystemExit("set WALK_FAKE_ONLY=1: this harness uses fake ticks only")
    if "walk" not in os.environ.get("DATABASE_URL", "").rsplit("/", 1)[-1]:
        raise SystemExit("DATABASE_URL must name a disposable database containing 'walk'")
    if os.environ.get("LIVE_RUNNER_ENABLED", "false").lower() in ("1", "true", "yes"):
        raise SystemExit("LIVE_RUNNER_ENABLED must stay false; the harness runs its own loop")


class SimClock:
    """Simulated IST session time, running SPEED times faster than the wall clock."""

    def __init__(self) -> None:
        from app.core.time import IST

        self._real0 = time.monotonic()
        self._sim0 = IST.localize(SIM_START_IST).astimezone(UTC)

    def __call__(self) -> datetime:
        return self._sim0 + timedelta(seconds=(time.monotonic() - self._real0) * SPEED)


def _log_wire(at: datetime, kind: str, keys: str) -> None:
    with WIRE_LOG.open("a") as handle:
        handle.write(f"{at.isoformat()} {kind} {keys}\n")


class WalkTransport:
    """A scripted socket: records what the feed sends and streams random-walk quotes."""

    prices: dict[str, float] = dict(START_PRICE)
    rng = random.Random(7)

    def __init__(self, clock: SimClock) -> None:
        self._clock = clock
        self._keys: list[str] = []
        self._turn = 0

    async def connect(self, url: str) -> None:
        _log_wire(self._clock(), "connect", url)

    async def send(self, text: str) -> None:
        frame = json.loads(text)
        kind = str(frame.get("t", "?"))
        keys = [k for k in str(frame.get("k", "")).split("#") if k]
        _log_wire(self._clock(), kind, "#".join(keys))
        if kind == "t":
            self._keys = sorted(set(self._keys) | set(keys))
        elif kind == "u":
            self._keys = [k for k in self._keys if k not in keys]

    async def recv(self) -> str:
        from app.core.time import to_ist

        while PAUSE_FILE.exists():
            await asyncio.sleep(0.2)
        await asyncio.sleep(TICK_SECONDS)
        if not self._keys:
            return json.dumps({"t": "h"})
        self._turn = (self._turn + 1) % len(self._keys)
        exchange, token = self._keys[self._turn].split("|", 1)
        price = WalkTransport.prices.get(token, 100.0) + WalkTransport.rng.uniform(-1.0, 1.0)
        WalkTransport.prices[token] = price
        return json.dumps(
            {
                "t": "tf",
                "e": exchange,
                "tk": token,
                "lp": f"{price:.2f}",
                "bp1": f"{price - 0.5:.2f}",
                "sp1": f"{price + 0.5:.2f}",
                "bq1": "100",
                "sq1": "100",
                "v": "1000",
                "ft": to_ist(self._clock()).strftime("%d-%m-%Y %H:%M:%S"),
            }
        )

    async def close(self) -> None:
        return None


def _migrate_and_seed(backend: Path) -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=backend, check=True)
    subprocess.run([sys.executable, "-m", "scripts.seed"], cwd=backend, check=True)


def _walk_master_csv(directory: Path) -> str:
    """The fixture's header and its NIFTY future and options, renamed to a December expiry."""
    lines = FIXTURE.read_text().splitlines()
    derivatives = [line for line in lines[1:] if line.split(",")[5] in ("FUTIDX", "OPTIDX")]
    rows = [
        line.replace("NIFTY26NOV", "NIFTY26DEC").replace("26-NOV-2026", "31-DEC-2026")
        for line in derivatives
    ]
    text = lines[0] + "\n" + "\n".join(rows) + "\n"
    (directory / "walk_scrip_master.csv").write_text(text)
    return text


def _seed_walk_data(csv_text: str) -> None:
    from app.db.base import SessionLocal
    from app.db.models import Strategy, StrategyVersion, User
    from app.live.master import refresh_scrip_master
    from app.paper.service import create_account

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == "owner@local").one()
        create_account(db, user, name="Walk live", capital=Decimal("5000000"))
        strategy = Strategy(user_id=user.id, name="Walk always", description="")
        db.add(strategy)
        db.flush()
        db.add(
            StrategyVersion(
                strategy_id=strategy.id,
                version_int=1,
                dsl_json=WALK_DSL,
                dsl_schema_version="1.0",
                validated=True,
            )
        )
        db.commit()
        refresh_scrip_master(db, csv_text, date(2026, 11, 26))
        # The live index takes its token from the underlying's spot instrument (D119).
        from app.db.models import FnoUnderlying, Instrument

        spot = Instrument(
            symbol="NIFTY 50",
            exchange="NSE",
            segment="IDX",
            name="Nifty 50",
            instrument_token="26000",
            underlying_symbol="NIFTY",
        )
        db.add(spot)
        db.flush()
        db.query(FnoUnderlying).filter(FnoUnderlying.key == "NIFTY").one().spot_instrument_id = (
            spot.id
        )
        db.commit()
    finally:
        db.close()


def _build_runtime(clock: SimClock):
    from app.core.config import get_settings
    from app.db import base as db_base
    from app.live import runtime as runtime_module
    from app.live.feed import FlattradeFeed
    from app.live.flattrade_api import FlattradeClient
    from app.live.quotes import QuoteBook, rules_from_settings
    from app.live.runner import LiveRunner
    from app.live.runtime import LiveRuntime
    from app.live.session import SessionStore

    settings = get_settings()
    sessions = SessionStore(clock=clock)
    quotes = QuoteBook()
    client = FlattradeClient(settings, sessions)  # not used for calls in the walk
    runner = LiveRunner(
        session_factory=db_base.SessionLocal,
        sessions=sessions,
        quotes=quotes,
        rules=rules_from_settings(settings),
        settings=settings,
        pull_quote=None,  # no REST fallback: the walk never calls a broker
        fetch_master=None,
        clock=clock,
    )
    feed = FlattradeFeed(
        url=settings.flattrade_ws_url,
        credentials=lambda: (
            None if (login := sessions.current()) is None else (login.client, login.token)
        ),
        transport_factory=lambda: WalkTransport(clock),
        quotes=quotes,
        clock=clock,
        stale_seconds=settings.feed_stale_seconds,
        on_token_expired=sessions.clear,
        on_applied=runner.on_quote_applied,
    )
    runner.attach(feed)
    runtime = LiveRuntime(
        settings=settings,
        sessions=sessions,
        quotes=quotes,
        client=client,
        runner=runner,
        feed=feed,
    )
    runtime_module._runtime = runtime
    sessions.store(token="WALK-TOKEN", client="WALK01")
    return runtime


def _start_loops(runtime) -> None:
    async def run() -> None:
        stop = asyncio.Event()
        await asyncio.gather(
            runtime.feed.run(stop),
            runtime.runner.run_forever(stop, interval=0.1),
        )

    threading.Thread(target=lambda: asyncio.run(run()), daemon=True, name="walk-loops").start()


def main() -> None:
    _guard()
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    PAUSE_FILE.unlink(missing_ok=True)
    WIRE_LOG.write_text("")

    backend = Path(__file__).resolve().parent.parent
    _migrate_and_seed(backend)
    clock = SimClock()

    import app.api.broker as broker_api

    broker_api.now_utc = clock  # the status endpoint uses the same clock as the feed
    with tempfile.TemporaryDirectory() as tmp:
        csv_text = _walk_master_csv(Path(tmp))
        _seed_walk_data(csv_text)
    runtime = _build_runtime(clock)
    _start_loops(runtime)

    import uvicorn

    from app.main import app

    print(f"walk ready on http://127.0.0.1:{args.port} (owner@local / changeme)", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
