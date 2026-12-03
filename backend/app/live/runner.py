"""The live runner (D80). One process holds a Postgres advisory lock and runs the loop.

Each loop: subscribe the watched contracts, turn applied quotes into minute bars, write the bars
that have closed, and step every enabled paper-live deployment. Halts apply to new entries only
(D77, D81, D84); exits still run through the engine (D47).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Any, cast

from sqlalchemy import select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.alerts.events import daily_summary, deployment_error, feed_halt, token_expired
from app.alerts.service import notify
from app.brokers.live import BrokerSession, LiveFeed
from app.core.config import Settings
from app.core.errors import ValidationError
from app.core.sessions import is_market_open, is_trading_day
from app.core.time import as_utc, now_utc, to_ist
from app.db.models import (
    Account,
    Instrument,
    PaperDeployment,
    RiskEvent,
    StrategyVersion,
    SystemControl,
)
from app.fno.underlyings import underlying_strike_step
from app.live.bars import ClosedMinute, MinuteBuilder
from app.live.controls import global_kill_on
from app.live.master import (
    is_listed_today,
    live_index_instrument,
    nse_venue,
    refresh_scrip_master,
)
from app.live.quotes import Quote, QuoteBook, QuoteRules
from app.live.steps import LiveHalt, live_halt, step_live
from app.live.store import write_live_minutes
from app.live.subscriptions import CHAIN_EXPIRIES, CHAIN_WIDTH, held_or_enabled
from app.options.selection import atm_strike
from app.paper.risk import RULE_FEED_HALT, RULE_PAUSED
from app.paper.summary import DaySummary, summarize_user, summary_text
from app.strategies.dsl import StrategyDSL

LOCK_KEY = 811_002_026  # Postgres advisory lock for the single live runner (D80)
FALLBACK_MAX_KEYS = 10  # REST quote fallback calls per loop
FALLBACK_FRESH_SECONDS = 2
MASTER_REFRESH_AT = time(8, 45)  # IST; the day's NFO master is imported before the session
SUMMARY_AT = time(15, 35)  # IST; the daily summary goes out once the close is processed
SUMMARY_KEY = "daily_summary_sent"
PAPER_LIVE = "paper-live"

QuotePull = Callable[[str, str, datetime], Quote | None]  # stores the quote, returns it
logger = logging.getLogger(__name__)


PAUSED_HALT = LiveHalt(RULE_PAUSED, "deployment paused: no new entries; a held position still runs")


def _cutoff(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


class LiveRunner:
    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        sessions: BrokerSession,
        quotes: QuoteBook,
        rules: QuoteRules,
        settings: Settings,
        pull_quote: QuotePull | None = None,
        fetch_master: Callable[[], str] | None = None,
        exchange_of: Callable[[Instrument], str] = nse_venue,
        clock: Callable[[], datetime] = now_utc,
    ) -> None:
        self._session_factory = session_factory
        self._sessions = sessions
        self._quotes = quotes
        self._rules = rules
        self._settings = settings
        self._cutoff = _cutoff(settings.entry_cutoff_ist)
        self._pull_quote = pull_quote
        self._exchange_of = exchange_of
        self._fetch_master = fetch_master
        self._master_day: date | None = None
        self._master_retry_at: datetime | None = None
        self._clock = clock
        self._feed: LiveFeed | None = None
        self._watch: dict[tuple[str, str], tuple[str, MinuteBuilder]] = {}
        self._subscribed: set[tuple[str, str]] = set()
        self._closed: dict[str, list[ClosedMinute]] = {}
        self._last_halt: dict[str, str] = {}
        self._lock_conn: Connection | None = None
        self.owns_lock = False
        self.last_run_at: datetime | None = None
        self.last_error = ""
        self.last_summary: dict[str, Any] = {}

    def attach(self, feed: LiveFeed) -> None:
        self._feed = feed

    def on_quote_applied(self, quote: Quote) -> None:
        entry = self._watch.get((quote.exchange, quote.token))
        if entry is None:
            return
        instrument_id, builder = entry
        builder.on_quote(quote.received_at, quote.bid, quote.ask)
        if quote.ltp is not None:
            closed = builder.on_trade(quote.received_at, quote.ltp, quote.volume)
            self._closed.setdefault(instrument_id, []).extend(closed)

    def watch(self, instruments: list[Instrument]) -> list[tuple[str, str]]:
        keys: list[tuple[str, str]] = []
        for instrument in instruments:
            if not instrument.instrument_token:
                continue
            key = (self._exchange_of(instrument), instrument.instrument_token)
            if key not in self._watch:
                self._watch[key] = (instrument.id, MinuteBuilder())
            keys.append(key)
        return keys

    def ensure_lock(self, engine: Engine) -> bool:
        """Take the single-runner lock. SQLite (tests) has one process, so it always holds."""
        if self.owns_lock:
            return True
        if engine.dialect.name != "postgresql":
            self.owns_lock = True
            return True
        conn = engine.connect()
        got = bool(conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar())
        if got:
            self._lock_conn = conn
            self.owns_lock = True
        else:
            conn.close()
        return got

    def release_lock(self) -> None:
        if self._lock_conn is not None:
            self._lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            self._lock_conn.close()
        self._lock_conn = None
        self.owns_lock = False

    def run_once(self, now: datetime) -> dict[str, Any]:
        now = as_utc(now)
        self.last_run_at = now
        db = self._session_factory()
        try:
            if not self.ensure_lock(cast(Engine, db.get_bind())):
                return {"skipped": "another process holds the live runner lock"}
            self._maybe_refresh_master(db, now)
            self._maybe_send_summary(db, now)
            if not is_market_open(now):
                return {"skipped": "outside the NSE session"}
            feed_stale = self._feed.is_stale(now) if self._feed is not None else True
            if self._feed is not None and self._feed.last_message_at is not None:
                for _, builder in self._watch.values():
                    builder.feed_alive(self._feed.last_message_at)
            if feed_stale:
                self._rest_fallback(now)
            halt = live_halt(
                token_ok=self._sessions.current() is not None,
                feed_stale=feed_stale,
                after_cutoff=to_ist(now).time() >= self._cutoff,
            )
            self._refresh_watch(db, now)
            self._write_closed(db, now)
            kill = global_kill_on(db)
            summary: dict[str, Any] = {}
            deployments = held_or_enabled(db)
            self._alert_halt(halt, bool(deployments))
            for dep in deployments:
                dep_halt = halt
                if not dep.enabled and halt is None:
                    dep_halt = PAUSED_HALT  # paused, still holding: exits run, entries do not
                summary[dep.id] = self._step(db, dep, now, dep_halt, kill)
            self.last_summary = {"halt": halt.reason if halt else None, "deployments": summary}
            return self.last_summary
        finally:
            db.close()

    def _maybe_send_summary(self, db: Session, now: datetime) -> None:
        """Send the daily paper-live summary once per trading day, after the close (docs/20).

        The day is recorded before sending, so a restart cannot send it twice. A failure here is
        logged and never stops the loop.
        """
        if not self._settings.alert_daily_summary:
            return
        local = to_ist(now)
        if local.time() < SUMMARY_AT or not is_trading_day(local.date()):
            return
        row = db.get(SystemControl, SUMMARY_KEY)
        if row is not None and row.value == local.date().isoformat():
            return
        today = local.date().isoformat()
        try:
            if row is None:
                db.add(SystemControl(key=SUMMARY_KEY, value=today, updated_at=now))
            else:
                row.value, row.updated_at = today, now
            db.commit()
            items: list[DaySummary] = []
            for user_id in db.scalars(select(Account.user_id).distinct()):
                items.extend(summarize_user(db, user_id, local.date(), PAPER_LIVE, now))
            if items:
                notify(daily_summary(local.date(), summary_text(local.date(), PAPER_LIVE, items)))
        except Exception as exc:
            db.rollback()
            self.last_error = f"daily summary: {type(exc).__name__}"
            logger.exception("daily summary failed")

    def _maybe_refresh_master(self, db: Session, now: datetime) -> None:
        """Once per trading day from 08:45 IST, import the NFO master (docs/20 section 4).

        A failure is recorded and retried after five minutes, not on every loop.
        """
        if self._fetch_master is None:
            return
        local = to_ist(now)
        if local.time() < MASTER_REFRESH_AT or local.date() == self._master_day:
            return
        if not is_trading_day(local.date()):
            return
        if self._master_retry_at is not None and now < self._master_retry_at:
            return
        try:
            refresh_scrip_master(db, self._fetch_master(), local.date())
        except Exception as exc:
            db.rollback()
            self.last_error = f"master refresh: {type(exc).__name__}"
            self._master_retry_at = now + timedelta(minutes=5)
            return
        self._master_day = local.date()
        self._master_retry_at = None

    def _step(
        self, db: Session, dep: PaperDeployment, now: datetime, halt: LiveHalt | None, kill: bool
    ) -> dict[str, Any]:
        try:
            result = step_live(db, dep, now=now, halt=halt, global_kill=kill, rules=self._rules)
        except Exception as exc:  # isolate one deployment from the others; recorded below
            db.rollback()
            self.last_error = f"{dep.id}: {type(exc).__name__}"
            logger.exception("live step failed for deployment %s", dep.id)
            notify(deployment_error(dep.id, type(exc).__name__))
            return {"error": type(exc).__name__}
        self._record_halt(db, dep, halt, now)
        return result

    def _alert_halt(self, halt: LiveHalt | None, has_deployments: bool) -> None:
        """Tell the operator about a feed or session halt, but only while something is running."""
        if halt is None or halt.rule != RULE_FEED_HALT or not has_deployments:
            return
        if self._sessions.current() is None:
            notify(token_expired())
        else:
            notify(feed_halt(halt.reason))

    def _record_halt(
        self, db: Session, dep: PaperDeployment, halt: LiveHalt | None, now: datetime
    ) -> None:
        key = f"{halt.rule}:{halt.reason}" if halt is not None else ""
        if self._last_halt.get(dep.id, "") == key:
            return
        self._last_halt[dep.id] = key
        if halt is not None:
            db.add(
                RiskEvent(
                    account_id=dep.account_id,
                    deployment_id=dep.id,
                    order_id=None,
                    rule=halt.rule,
                    decision="HALT",
                    reason=halt.reason[:255],
                    ts_utc=now,
                )
            )
            db.commit()

    def _write_closed(self, db: Session, now: datetime) -> None:
        for instrument_id, builder in self._watch.values():
            self._closed.setdefault(instrument_id, []).extend(builder.close_due(now))
        for instrument_id, minutes in list(self._closed.items()):
            if not minutes:
                continue
            instrument = db.get(Instrument, instrument_id)
            if instrument is None:
                continue
            write_live_minutes(db, instrument, minutes)
            self._closed[instrument_id] = []

    def _refresh_watch(self, db: Session, now: datetime) -> None:
        """Subscribe the traded contracts, the live index, and the option window (docs/20 s4)."""
        if self._feed is None:
            return
        today = to_ist(now).date()
        wanted: list[Instrument] = []
        for dep in held_or_enabled(db):
            instrument = db.get(Instrument, dep.instrument_id)
            version = db.get(StrategyVersion, dep.strategy_version_id)
            if instrument is None or version is None:
                continue
            wanted.append(instrument)
            if instrument.underlying_symbol is None:
                continue
            try:
                index = live_index_instrument(db, instrument.underlying_symbol)
            except ValidationError as exc:
                # No spot token in the contract files: no live spot or option window for this one
                # deployment; the others keep running, and its own step reports the reason.
                logger.warning("no live spot for %s: %s", instrument.underlying_symbol, exc.message)
                continue
            wanted.append(index)
            # An option strategy runs on the live index, so the window must come from the index.
            if StrategyDSL.model_validate(version.dsl_json).option is not None:
                wanted.extend(self._option_window(db, index, today))
        keys = set(self.watch(wanted))
        stale = self._subscribed - keys
        if stale:
            self._feed.unsubscribe(sorted(stale))
            for key in stale:
                self._watch.pop(key, None)
        self._feed.subscribe(sorted(keys))
        self._subscribed = keys

    def _option_window(self, db: Session, index: Instrument, today: date) -> list[Instrument]:
        underlying = index.underlying_symbol or ""
        index_key = (self._exchange_of(index), index.instrument_token or "")
        quote = self._quotes.get(*index_key)
        if quote is None or quote.ltp is None or not underlying:
            return []
        step = underlying_strike_step(db, underlying)
        if step is None:
            return []  # no listed options, so no window; nothing is guessed
        centre = atm_strike(quote.ltp, step)
        expiries = sorted(
            {
                row.expiry_date
                for row in db.scalars(
                    select(Instrument).where(
                        Instrument.segment == "OPT",
                        Instrument.underlying_symbol == underlying,
                        Instrument.expiry_date.is_not(None),
                    )
                ).all()
                if row.expiry_date is not None and is_listed_today(row, today)
            }
        )[:CHAIN_EXPIRIES]
        low = centre - step * CHAIN_WIDTH
        high = centre + step * CHAIN_WIDTH
        return list(
            db.scalars(
                select(Instrument).where(
                    Instrument.segment == "OPT",
                    Instrument.underlying_symbol == underlying,
                    Instrument.expiry_date.in_(expiries),
                    Instrument.strike >= low,
                    Instrument.strike <= high,
                )
            ).all()
        )

    def _rest_fallback(self, now: datetime) -> int:
        """While the socket is down, pull quotes over REST so bars keep closing (docs/20 s2.4)."""
        if self._pull_quote is None:
            return 0
        pulled = 0
        for exchange, token in list(self._watch.keys())[:FALLBACK_MAX_KEYS]:
            quote = self._quotes.get(exchange, token)
            age = None if quote is None else (now - quote.received_at).total_seconds()
            if age is not None and age < FALLBACK_FRESH_SECONDS:
                continue
            try:
                fresh = self._pull_quote(exchange, token, now)
            except Exception as exc:  # a failed pull is recorded and skipped, not retried here
                self.last_error = type(exc).__name__
                continue
            if fresh is not None:
                self.on_quote_applied(fresh)
            pulled += 1
        return pulled

    async def run_forever(self, stop: asyncio.Event, interval: float = 1.0) -> None:
        while not stop.is_set():
            try:
                await asyncio.to_thread(self.run_once, self._clock())
            except Exception as exc:  # the loop keeps running; the error is in status
                self.last_error = type(exc).__name__
                logger.exception("live runner loop failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
            except TimeoutError:
                continue

    def status(self) -> dict[str, Any]:
        return {
            "owns_lock": self.owns_lock,
            "last_run_at": None if self.last_run_at is None else self.last_run_at.isoformat(),
            "watching": len(self._watch),
            "subscribed": len(self._subscribed),
            "last_error": self.last_error,
            "last_summary": self.last_summary,
        }
