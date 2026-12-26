"""Core ORM models for M1 (users, accounts, risk profiles, instruments).

Full ERD is in docs/04_DATABASE_ERD.md. Later milestones add candles, strategies,
orders, executions, positions, ledger, backtests, etc.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    inspect,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin

MONEY = Numeric(20, 6)  # Decimal money — never float (D8)
VOLUME = Numeric(24, 6)  # Traded quantity / open interest


PAPER_LIVE_MODE = "paper-live"  # deployments stepped by the live runner (D80)
ROLE_OWNER = "owner"
ROLE_MEMBER = "member"
ROLES = (ROLE_OWNER, ROLE_MEMBER)


class User(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('owner', 'member')", name="ck_users_role"),)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    # owner: runs this server (live feed, ingest, global kill switch, users). member: own data only.
    role: Mapped[str] = mapped_column(String(16), default="member")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    accounts: Mapped[list[Account]] = relationship(back_populates="user")


class RiskProfile(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "risk_profiles"
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    max_order_qty: Mapped[int] = mapped_column(default=1000)
    max_notional: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("1000000"))
    max_open_positions: Mapped[int] = mapped_column(default=10)
    max_trade_loss: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))  # 0 = no limit
    max_daily_loss: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("20000"))
    kill_switch: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(default=1)


class Account(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "accounts"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(120))
    market: Mapped[str] = mapped_column(String(10), default="IN")
    mode: Mapped[str] = mapped_column(String(20), default="paper")  # paper only in Phase 1
    base_currency: Mapped[str] = mapped_column(String(8), default="INR")
    capital_allocation: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("100000"))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    user: Mapped[User] = relationship(back_populates="accounts")


class Instrument(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "instruments"
    symbol: Mapped[str] = mapped_column(String(50), index=True)
    exchange: Mapped[str] = mapped_column(String(10), default="NSE")
    segment: Mapped[str] = mapped_column(String(10), default="EQ")  # EQ/IDX/FUT/OPT
    name: Mapped[str] = mapped_column(String(120), default="")
    isin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    lot_size: Mapped[int] = mapped_column(default=1)
    tick_size: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0.05"))
    instrument_token: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # F&O fields (nullable until Phase 1b)
    underlying_symbol: Mapped[str | None] = mapped_column(String(50), nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    strike: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    option_type: Mapped[str | None] = mapped_column(String(2), nullable=True)  # CE/PE
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # "" for instruments that predate Phase 1b; "synthetic" for generated F&O contracts (D53).
    data_source: Mapped[str] = mapped_column(String(16), default="")
    # False for an index that is only watched and charted (the volatility index, exchange test
    # indices): no strategy may trade it (D119).
    tradable: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())


class Candle(UUIDMixin, Base):
    __tablename__ = "candles"
    __table_args__ = (
        UniqueConstraint("instrument_id", "timeframe", "ts_utc", name="uq_candles_bar"),
    )
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), index=True)
    timeframe: Mapped[str] = mapped_column(String(4))  # 1m,3m,5m,15m,30m,60m,1d
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # bar open time, UTC
    open: Mapped[Decimal] = mapped_column(MONEY)
    high: Mapped[Decimal] = mapped_column(MONEY)
    low: Mapped[Decimal] = mapped_column(MONEY)
    close: Mapped[Decimal] = mapped_column(MONEY)
    volume: Mapped[Decimal] = mapped_column(VOLUME)
    open_interest: Mapped[Decimal | None] = mapped_column(VOLUME, nullable=True)
    # Forex only: average ask minus bid during the bar, in price units. OHLC is the mid price.
    spread: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    quality_flags: Mapped[str] = mapped_column(String(64), default="")  # comma-separated, e.g. GAP


class IngestionJob(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "ingestion_jobs"
    source: Mapped[str] = mapped_column(String(32))  # csv (more adapters later)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"))
    timeframe: Mapped[str] = mapped_column(String(4))
    from_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    to_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))  # SUCCEEDED / FAILED
    rows_ingested: Mapped[int] = mapped_column(default=0)
    quality_report_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class Strategy(UUIDMixin, TimestampMixin, Base):
    """A named strategy owned by a user. Its rules live in immutable `StrategyVersion` rows
    (docs/04)."""

    __tablename__ = "strategies"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(500), default="")


class StrategyVersion(UUIDMixin, TimestampMixin, Base):
    """Immutable, validated DSL snapshot. The API never updates a row; a change creates a new
    version."""

    __tablename__ = "strategy_versions"
    __table_args__ = (UniqueConstraint("strategy_id", "version_int", name="uq_strategy_version"),)
    strategy_id: Mapped[str] = mapped_column(ForeignKey("strategies.id"), index=True)
    version_int: Mapped[int] = mapped_column()
    dsl_json: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    dsl_schema_version: Mapped[str] = mapped_column(String(8))
    validated: Mapped[bool] = mapped_column(Boolean, default=True)


class BacktestRun(UUIDMixin, TimestampMixin, Base):
    """One synchronous backtest over a strategy version. Immutable once stored
    (docs/04 backtest_runs).

    Only successful runs are stored. A refused run (quality gate, unsupported scope) is returned
    as an error and leaves no row. `result_sha256` hashes `report_json`; equal inputs must give an
    equal hash.
    """

    __tablename__ = "backtest_runs"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    strategy_version_id: Mapped[str] = mapped_column(ForeignKey("strategy_versions.id"), index=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), index=True)
    timeframe: Mapped[str] = mapped_column(String(4))
    from_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    to_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="SUCCEEDED")
    cost_model_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    data_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    report_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    result_sha256: Mapped[str] = mapped_column(String(64))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Option runs only (D108): which premiums the run used, MODEL or REAL, and why. Kept outside
    # `report_json` so a model run keeps the hash it had before this column existed.
    premium_source_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class BacktestSweep(UUIDMixin, TimestampMixin, Base):
    """One parameter sweep over a strategy version (D108). The variants exist only in memory:
    no strategy version and no backtest run is stored for them. `result_sha256` hashes
    `result_json`; equal inputs must give an equal hash."""

    __tablename__ = "backtest_sweeps"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    strategy_version_id: Mapped[str] = mapped_column(ForeignKey("strategy_versions.id"), index=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), index=True)
    timeframe: Mapped[str] = mapped_column(String(4))
    from_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    to_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    split_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rank_by: Mapped[str] = mapped_column(String(32))
    combinations: Mapped[int] = mapped_column()
    result_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    result_sha256: Mapped[str] = mapped_column(String(64))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BacktestMetric(UUIDMixin, Base):
    __tablename__ = "backtest_metrics"
    run_id: Mapped[str] = mapped_column(ForeignKey("backtest_runs.id"), unique=True)
    net_return: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    cagr: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    max_drawdown: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    win_rate: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    profit_factor: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    expectancy: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    avg_win: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    avg_loss: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    payoff_ratio: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    exposure: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    turnover: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    sharpe_like: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON)


class BacktestTrade(UUIDMixin, Base):
    __tablename__ = "backtest_trades"
    run_id: Mapped[str] = mapped_column(ForeignKey("backtest_runs.id"), index=True)
    seq: Mapped[int] = mapped_column()
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"))
    side: Mapped[str] = mapped_column(String(4), default="BUY")  # long-only in M5
    qty: Mapped[int] = mapped_column()
    entry_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    entry_price: Mapped[Decimal] = mapped_column(MONEY)
    exit_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    exit_price: Mapped[Decimal] = mapped_column(MONEY)
    exit_reason: Mapped[str] = mapped_column(String(64))
    gross_pnl: Mapped[Decimal] = mapped_column(MONEY)
    costs: Mapped[Decimal] = mapped_column(MONEY)
    pnl: Mapped[Decimal] = mapped_column(MONEY)  # net of costs
    mae: Mapped[Decimal] = mapped_column(MONEY)
    mfe: Mapped[Decimal] = mapped_column(MONEY)
    costs_json: Mapped[dict[str, Any]] = mapped_column(JSON)


# ---------------------------------------------------------------------------
# Paper trading (M6, docs/04, docs/07 Part B). Append-only where noted; rows are never edited
# to fix history.
# ---------------------------------------------------------------------------


class PaperDeployment(UUIDMixin, TimestampMixin, Base):
    """A strategy version running in paper mode on one instrument of one account.

    `engine_state_json` holds the engine cursor, pending order, open position, and daily P&L, so a
    restart resumes exactly where the last step stopped.
    """

    __tablename__ = "paper_deployments"
    __table_args__ = (
        UniqueConstraint(
            "account_id", "instrument_id", name="uq_paper_deployment_account_instrument"
        ),
    )
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    strategy_version_id: Mapped[str] = mapped_column(ForeignKey("strategy_versions.id"), index=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), index=True)
    mode: Mapped[str] = mapped_column(String(20), default="paper")
    timeframe: Mapped[str] = mapped_column(String(4))
    from_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    slippage_bps: Mapped[Decimal] = mapped_column(MONEY)
    cost_model_id: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    engine_state_json: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )
    # specific = this instrument; continuous = stitch the underlying's futures (1b-a).
    contract_mode: Mapped[str] = mapped_column(String(16), default="specific")
    lots_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # rules = the strategy's entry/exit rules decide; external = outside signals decide (D96).
    signal_source: Mapped[str] = mapped_column(String(16), default="rules")
    # SHA-256 of the webhook token; the token itself is shown once and never stored.
    signal_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class Order(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_orders_idempotency_key"),)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    deployment_id: Mapped[str | None] = mapped_column(
        ForeignKey("paper_deployments.id"), nullable=True, index=True
    )
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"))
    mode: Mapped[str] = mapped_column(String(20), default="paper")
    side: Mapped[str] = mapped_column(String(4))
    order_type: Mapped[str] = mapped_column(String(10), default="MARKET")
    qty: Mapped[int] = mapped_column(Integer)
    ref_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    status: Mapped[str] = mapped_column(String(16))  # FILLED / REJECTED
    reason: Mapped[str] = mapped_column(String(255), default="")
    decided_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str] = mapped_column(String(160))


class OrderEvent(Base):
    """Append-only order lifecycle log (CREATED, RISK_APPROVED, RISK_REJECTED, FILLED)."""

    __tablename__ = "order_events"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(24))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Execution(Base):
    """Append-only fill record. Positions and cash are rebuilt from these rows in reconciliation."""

    __tablename__ = "executions"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"))
    side: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    # Margin blocked on an opening fill, released on the closing fill. 0 for notional (equity)
    # fills.
    margin: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    cash_model: Mapped[str] = mapped_column(String(16), default="notional")  # notional | margin
    price: Mapped[Decimal] = mapped_column(MONEY)
    fee: Mapped[Decimal] = mapped_column(MONEY)
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Position(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "positions"
    __table_args__ = (
        UniqueConstraint("account_id", "instrument_id", name="uq_position_account_instrument"),
    )
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"))
    net_qty: Mapped[int] = mapped_column(Integer, default=0)
    avg_price: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    realized_pnl: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))


class CashLedger(Base):
    """Append-only cash movements. Each row carries the running balance after it."""

    __tablename__ = "cash_ledger"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    entry_type: Mapped[str] = mapped_column(String(16))  # ADJUST / TRADE / FEE
    amount: Mapped[Decimal] = mapped_column(MONEY)
    balance_after: Mapped[Decimal] = mapped_column(MONEY)
    ref_order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RiskEvent(Base):
    """Append-only risk and data-quality decisions (REJECT, HALT, INFO)."""

    __tablename__ = "risk_events"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    deployment_id: Mapped[str | None] = mapped_column(
        ForeignKey("paper_deployments.id"), nullable=True
    )
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    rule: Mapped[str] = mapped_column(String(40))
    decision: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(255))
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class InstrumentLotSize(UUIDMixin, TimestampMixin, Base):
    """Lot size history. Sizing uses the row effective on the trade date, never a later revision
    (D55)."""

    __tablename__ = "instrument_lot_sizes"
    __table_args__ = (
        UniqueConstraint(
            "underlying_symbol", "instrument_id", "effective_from", name="uq_lot_size_as_of"
        ),
        # Values mirror LOT_SOURCE in fno/synthetic.py; the migration uses the same literals.
        CheckConstraint("source IN ('SYNTHETIC', 'SCRIP_MASTER')", name="ck_lot_size_source"),
    )
    underlying_symbol: Mapped[str] = mapped_column(String(50), index=True)
    instrument_id: Mapped[str] = mapped_column(String(64), default="")  # "" = underlying-level row
    effective_from: Mapped[date] = mapped_column(Date)
    lot_size: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(32), default="SYNTHETIC")


class InstrumentMasterSnapshot(UUIDMixin, TimestampMixin, Base):
    """One captured instrument-master file. Daily self-capture starts here (docs/15, D54)."""

    __tablename__ = "instrument_master_snapshots"
    __table_args__ = (UniqueConstraint("snapshot_date", "source", name="uq_snapshot_date_source"),)
    snapshot_date: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(32))
    sha256: Mapped[str] = mapped_column(String(64))
    row_count: Mapped[int] = mapped_column(Integer)


FNO_UNDERLYING_KINDS = ("index", "stock")
FNO_UNDERLYING_SOURCES = ("scrip_master", "synthetic_sample")


class FnoUnderlying(UUIDMixin, TimestampMixin, Base):
    """An F&O underlying, taken from the broker's contract files (D119). Never deleted: a name
    missing from a complete new file becomes inactive. Expiries are the ones listed in the file,
    never a weekday rule; the strike step is derived from the listed strikes."""

    __tablename__ = "fno_underlyings"
    __table_args__ = (
        CheckConstraint("kind IN ('index', 'stock')", name="ck_fno_underlying_kind"),
        CheckConstraint(
            "source IN ('scrip_master', 'synthetic_sample')", name="ck_fno_underlying_source"
        ),
    )
    key: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    kind: Mapped[str] = mapped_column(String(8))  # index | stock
    segment: Mapped[str] = mapped_column(String(4), default="NFO")  # NFO (NSE) | BFO (BSE)
    spot_instrument_id: Mapped[str | None] = mapped_column(
        ForeignKey("instruments.id"), nullable=True
    )
    aliases: Mapped[list[Any]] = mapped_column(JSON, default=list)  # upper case
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    strike_step: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    # {"FUT": ["2026-12-29", ...], "OPT": [...]}, from the listed contracts.
    expiries: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    first_seen: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_seen: Mapped[date | None] = mapped_column(Date, nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="scrip_master")
    # True for the five names of the offline synthetic sample (docs/19), also when a real file
    # lists them too: synthetic futures and option premiums exist for these names only.
    sample: Mapped[bool] = mapped_column(Boolean, default=False)


class MarketSnapshot(UUIDMixin, Base):
    """One stock's end-of-day row from an NSE CM bhavcopy the owner imported (C-3, D132).

    Used by the heatmap and movers only: snapshots never become chart bars (D63). Importing a date
    again replaces every row of that date."""

    __tablename__ = "market_snapshots"
    __table_args__ = (
        UniqueConstraint("trade_date", "symbol", "series", name="uq_market_snapshots_day_symbol"),
    )
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    symbol: Mapped[str] = mapped_column(String(50))
    series: Mapped[str] = mapped_column(String(4))
    isin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    instrument_id: Mapped[str | None] = mapped_column(ForeignKey("instruments.id"), nullable=True)
    open: Mapped[Decimal] = mapped_column(MONEY)
    high: Mapped[Decimal] = mapped_column(MONEY)
    low: Mapped[Decimal] = mapped_column(MONEY)
    close: Mapped[Decimal] = mapped_column(MONEY)
    prev_close: Mapped[Decimal] = mapped_column(MONEY)
    volume: Mapped[int] = mapped_column(BigInteger)
    turnover: Mapped[Decimal] = mapped_column(Numeric(24, 2))
    trades: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="bhavcopy")
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TickRecording(UUIDMixin, TimestampMixin, Base):
    """An instrument whose trades the tick recorder stores while the live feed runs (C-5, D134).
    Removing the row stops the recording and keeps the ticks."""

    __tablename__ = "tick_recordings"
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), unique=True)


class MarketTick(Base):
    """One recorded trade print (C-5, D134): the volume traded between two feed updates, at the
    last price. `side` is an estimate: B = at or above the ask before it, S = at or below the bid,
    else by the direction of the price change, N = unknown. Ticks never become chart bars (D63)."""

    __tablename__ = "market_ticks"
    __table_args__ = (Index("ix_market_ticks_instrument_time", "instrument_id", "ts_utc"),)
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"))
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # when the update arrived
    price: Mapped[Decimal] = mapped_column(MONEY)
    qty: Mapped[int] = mapped_column(BigInteger)
    side: Mapped[str] = mapped_column(String(1))
    bid: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)  # best bid before the trade
    ask: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)


class FnoMasterImport(UUIDMixin, Base):
    """One attempt to bring in a contract file: when, how it went, and the digest of the bytes.
    A failed attempt leaves the stored data untouched and keeps its reason here."""

    __tablename__ = "fno_master_imports"
    __table_args__ = (
        CheckConstraint("status IN ('ok', 'unchanged', 'failed')", name="ck_fno_import_status"),
        Index("ix_fno_master_imports_kind", "kind", "started_at"),
    )
    # nfo_index | nfo_stock | bfo_index | nse_list | bse_list
    kind: Mapped[str] = mapped_column(String(20))
    trigger: Mapped[str] = mapped_column(String(10), default="daily")  # daily | manual | startup
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="failed")
    reason: Mapped[str] = mapped_column(String(300), default="")
    snapshot_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), default="")  # of the downloaded bytes
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    counts_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class SystemControl(Base):
    """Single-value operator controls (D79). Updated in place; history is in risk events."""

    __tablename__ = "system_controls"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LiveQuoteSnapshot(UUIDMixin, TimestampMixin, Base):
    """Latest real quote received before each minute ended (D83). Never estimated."""

    __tablename__ = "live_quote_snapshots"
    __table_args__ = (UniqueConstraint("instrument_id", "ts_utc", name="uq_live_quote_minute"),)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), index=True)
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # minute start, UTC
    bid: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    ask: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    ltp: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    quote_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BrokerConnection(UUIDMixin, TimestampMixin, Base):
    """A user's saved broker (D90, D91). Secrets are encrypted; `config` holds non-secret values.

    `is_live` marks the one connection per user that feeds live paper trading."""

    __tablename__ = "broker_connections"
    __table_args__ = (UniqueConstraint("user_id", "label", name="uq_broker_connection_label"),)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    broker_id: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(64))
    secrets_encrypted: Mapped[str] = mapped_column(Text, default="")
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    is_live: Mapped[bool] = mapped_column(Boolean, default=False)
    live_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_check_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_check_message: Mapped[str] = mapped_column(String(300), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AIConnection(UUIDMixin, TimestampMixin, Base):
    """A user's saved AI provider (D94). The API key is encrypted like broker secrets (D91).

    `config` holds non-secret settings: the model per use case and the monthly token budget."""

    __tablename__ = "ai_connections"
    __table_args__ = (UniqueConstraint("user_id", "label", name="uq_ai_connection_label"),)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    provider_id: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(64))
    secrets_encrypted: Mapped[str] = mapped_column(Text, default="")
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AICall(UUIDMixin, TimestampMixin, Base):
    """One AI request (D94): who, what for, which model, token counts and the outcome. The prompt
    and the answer are not stored."""

    __tablename__ = "ai_calls"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    connection_id: Mapped[str | None] = mapped_column(String, nullable=True)
    use_case: Mapped[str] = mapped_column(String(32))
    provider_id: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    outcome: Mapped[str] = mapped_column(String(24))  # ok | refused | truncated | error


class ExternalSignal(UUIDMixin, TimestampMixin, Base):
    """A signal received from outside for one deployment (D96). It is only a request: the engine
    decides at the close of the bar it arrived in, and every risk check still applies.

    status: PENDING (waiting for its bar to close) -> CONSUMED (the engine acted on it or sent it
    to the risk checks; see orders and risk events) | IGNORED (not applicable at its bar) |
    EXPIRED (its bar had already been processed)."""

    __tablename__ = "external_signals"
    __table_args__ = (
        UniqueConstraint("deployment_id", "dedupe_key", name="uq_external_signal_dedupe"),
        CheckConstraint(
            "action IN ('ENTER_LONG', 'ENTER_SHORT', 'EXIT')", name="ck_external_signal_action"
        ),
        CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'IGNORED', 'EXPIRED')",
            name="ck_external_signal_status",
        ),
    )
    deployment_id: Mapped[str] = mapped_column(ForeignKey("paper_deployments.id"), index=True)
    source: Mapped[str] = mapped_column(String(16))  # manual | webhook | telegram | ai
    action: Mapped[str] = mapped_column(String(16))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    status_reason: Mapped[str] = mapped_column(String(200), default="")
    bar_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str] = mapped_column(String(200), default="")
    dedupe_key: Mapped[str | None] = mapped_column(String(64), nullable=True)


class RateSet(UUIDMixin, TimestampMixin, Base):
    """A versioned set of charge and margin rates entered by the server owner (D97).

    DRAFT can be edited. ACTIVE is in force and can no longer be edited; ARCHIVED was in force
    before. To change active rates, create a new set and activate it, so every stored result
    keeps pointing at the exact rates that produced it."""

    __tablename__ = "rate_sets"
    __table_args__ = (
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'ARCHIVED')", name="ck_rate_set_status"),
    )
    version: Mapped[int] = mapped_column(Integer, unique=True)
    label: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="DRAFT")
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    rates_as_of: Mapped[date] = mapped_column(Date)
    note: Mapped[str] = mapped_column(String(500), default="")
    values: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MarketHoliday(Base):
    """An exchange holiday entered by the server owner (D102). Weekends need no row."""

    __tablename__ = "market_holidays"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), default="")


class FxPair(UUIDMixin, TimestampMixin, Base):
    """Forex pair details for an instrument with exchange "FX" (docs/17, simulation only)."""

    __tablename__ = "fx_pairs"
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), unique=True)
    base_currency: Mapped[str] = mapped_column(String(3))
    quote_currency: Mapped[str] = mapped_column(String(3))
    pip_size: Mapped[Decimal] = mapped_column(MONEY)  # 0.0001, or 0.01 for JPY and INR quotes
    quote_precision: Mapped[int] = mapped_column(Integer)  # decimals in a quoted price
    contract_size: Mapped[int] = mapped_column(Integer, default=100000)  # units in 1 standard lot
    typical_spread_pips: Mapped[Decimal] = mapped_column(MONEY)  # used when data has no spread


# ---------------------------------------------------------------------------
# Telegram signal reader (D107, docs/27). Paper only: a message can only become an outside signal.
# ---------------------------------------------------------------------------


class TelegramConnection(UUIDMixin, TimestampMixin, Base):
    """A user's Telegram reader credentials, encrypted like broker keys (D91). One per user.

    `account_key` is a non-secret id of the Telegram account (for a bot, its numeric id); it is
    unique so that two users never read with the same account. `cursor` is the reader's position.
    state: ok | unauthorized | conflict | unreadable | error."""

    __tablename__ = "telegram_connections"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_telegram_connection_user"),
        UniqueConstraint("account_key", name="uq_telegram_connection_account"),
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reader_id: Mapped[str] = mapped_column(String(32))
    secrets_encrypted: Mapped[str] = mapped_column(Text, default="")
    account_key: Mapped[str] = mapped_column(String(64))
    account_name: Mapped[str] = mapped_column(String(64), default="")
    cursor: Mapped[str] = mapped_column(String(64), default="")
    state: Mapped[str] = mapped_column(String(16), default="ok")
    last_error: Mapped[str] = mapped_column(String(200), default="")
    failures: Mapped[int] = mapped_column(Integer, default=0)
    last_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TelegramChat(UUIDMixin, TimestampMixin, Base):
    """A chat the reader has seen a message from, so the user can pick it. The title is outside
    text: shown as plain text only."""

    __tablename__ = "telegram_chats"
    __table_args__ = (
        UniqueConstraint("connection_id", "chat_id", name="uq_telegram_chat_connection_chat"),
    )
    connection_id: Mapped[str] = mapped_column(ForeignKey("telegram_connections.id"), index=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    title: Mapped[str] = mapped_column(String(120), default="")
    kind: Mapped[str] = mapped_column(String(16), default="")
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TelegramLink(UUIDMixin, TimestampMixin, Base):
    """One chat feeding one outside-signal deployment (paper, or an MT5 demo bot), with the user's
    parse rules."""

    __tablename__ = "telegram_links"
    __table_args__ = (
        UniqueConstraint("user_id", "chat_id", "deployment_id", name="uq_telegram_link_target"),
        UniqueConstraint(
            "user_id", "chat_id", "mt5_deployment_id", name="uq_telegram_link_mt5_target"
        ),
        CheckConstraint(
            "(deployment_id IS NULL) <> (mt5_deployment_id IS NULL)",
            name="ck_telegram_links_one_target",
        ),
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    connection_id: Mapped[str] = mapped_column(ForeignKey("telegram_connections.id"), index=True)
    # Exactly one target: an outside-signal paper deployment, or an outside-signal MT5 bot (D155).
    deployment_id: Mapped[str | None] = mapped_column(
        ForeignKey("paper_deployments.id"), index=True, nullable=True
    )
    mt5_deployment_id: Mapped[str | None] = mapped_column(
        ForeignKey("mt5_deployments.id"), index=True, nullable=True
    )
    chat_id: Mapped[int] = mapped_column(BigInteger)
    label: Mapped[str] = mapped_column(String(64), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    rules: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status_note: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TelegramMessage(UUIDMixin, TimestampMixin, Base):
    """One message read for one link: a short excerpt and what it became. The full text, the
    sender and media are not kept. Rows are pruned (30 days, newest 500 per link)."""

    __tablename__ = "telegram_messages"
    __table_args__ = (
        UniqueConstraint(
            "link_id", "chat_id", "message_id", "edit_version", name="uq_telegram_message_read"
        ),
    )
    link_id: Mapped[str] = mapped_column(ForeignKey("telegram_links.id"), index=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    message_id: Mapped[int] = mapped_column(BigInteger)
    edit_version: Mapped[int] = mapped_column(BigInteger, default=0)  # 0 = the original
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    forwarded: Mapped[bool] = mapped_column(Boolean, default=False)
    excerpt: Mapped[str] = mapped_column(String(120), default="")
    outcome: Mapped[str] = mapped_column(String(24))
    action: Mapped[str | None] = mapped_column(String(16), nullable=True)
    detail: Mapped[str] = mapped_column(String(200), default="")
    signal_id: Mapped[str | None] = mapped_column(String, nullable=True)


class Mt5Connection(UUIDMixin, TimestampMixin, Base):
    """One MT5 account reached through the bridge program in the user's terminal (docs/29).

    The bridge is identified by a pairing token; only its hash is stored. The MT5 login and
    password never reach this app. The facts below are what the bridge last reported; they are
    outside text and are shown as plain text only."""

    __tablename__ = "mt5_connections"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    label: Mapped[str] = mapped_column(String(64))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    bridge_version: Mapped[str] = mapped_column(String(16), default="")
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    account_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    terminal_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    quote_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # Step 1 (docs/29 section 10). Latest snapshots, replaced on each check-in; times are UTC.
    quotes_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    positions_json: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    orders_json: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    snapshot_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    server_utc_offset_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    symbols_count: Mapped[int] = mapped_column(Integer, default=0)  # active symbols
    watch_count: Mapped[int] = mapped_column(Integer, default=0)
    symbols_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    symbols_asked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    symbols_stamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    symbols_next_chunk: Mapped[int] = mapped_column(Integer, default=0)
    deals_asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deals_total: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # as reported
    deals_asked_total: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Step 2 (docs/29 section 12). What the bridge says about its own trading inputs, the balance
    # at the first check-in of the UTC day, and the risk settings the app enforces (per connection,
    # on this row so one row lock covers them).
    trading_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    day_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    day_start_balance: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    risk_max_lots_per_order: Mapped[Decimal] = mapped_column(VOLUME, default=Decimal("0.10"))
    risk_max_open_positions: Mapped[int] = mapped_column(Integer, default=3)
    risk_max_total_lots: Mapped[Decimal] = mapped_column(VOLUME, default=Decimal("0.30"))
    risk_daily_loss_limit: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    risk_require_stop: Mapped[bool] = mapped_column(Boolean, default=True)
    risk_kill_switch: Mapped[bool] = mapped_column(Boolean, default=False)
    risk_allowed_symbols: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    risk_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


PRICE = Numeric(28, 10)  # broker prices and symbol settings: more places than money needs
MT5_HISTORY_STATUSES = ("queued", "running", "done", "failed", "expired")


class Mt5Symbol(UUIDMixin, Base):
    """One tradable symbol of a connection's broker, exactly as the broker names it. `base_name`
    is the name cut at the first character that is not a letter or digit, upper-cased."""

    __tablename__ = "mt5_symbols"
    __table_args__ = (
        UniqueConstraint("connection_id", "name", name="uq_mt5_symbols_name"),
        Index("ix_mt5_symbols_base", "connection_id", "base_name"),
    )
    connection_id: Mapped[str] = mapped_column(ForeignKey("mt5_connections.id"))
    name: Mapped[str] = mapped_column(String(64))
    base_name: Mapped[str] = mapped_column(String(64))
    path: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(String(200), default="")
    digits: Mapped[int] = mapped_column(Integer)
    point: Mapped[Decimal] = mapped_column(PRICE)
    contract_size: Mapped[Decimal] = mapped_column(PRICE)
    tick_size: Mapped[Decimal] = mapped_column(PRICE)
    tick_value: Mapped[Decimal] = mapped_column(PRICE)
    volume_min: Mapped[Decimal] = mapped_column(PRICE)
    volume_max: Mapped[Decimal] = mapped_column(PRICE)
    volume_step: Mapped[Decimal] = mapped_column(PRICE)
    currency_base: Mapped[str] = mapped_column(String(16), default="")
    currency_profit: Mapped[str] = mapped_column(String(16), default="")
    currency_margin: Mapped[str] = mapped_column(String(16), default="")
    trade_mode: Mapped[int] = mapped_column(Integer)  # MT5 enum value
    calc_mode: Mapped[int] = mapped_column(Integer)  # MT5 enum value
    swap_mode: Mapped[int] = mapped_column(Integer)  # MT5 enum value
    swap_long: Mapped[Decimal] = mapped_column(PRICE)
    swap_short: Mapped[Decimal] = mapped_column(PRICE)
    stops_level: Mapped[int] = mapped_column(Integer)
    sessions_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Mt5Watch(UUIDMixin, Base):
    """A symbol whose quotes the bridge reports. At most 30 per connection."""

    __tablename__ = "mt5_watch"
    __table_args__ = (UniqueConstraint("connection_id", "symbol", name="uq_mt5_watch_symbol"),)
    connection_id: Mapped[str] = mapped_column(ForeignKey("mt5_connections.id"))
    symbol: Mapped[str] = mapped_column(String(64))
    position: Mapped[int] = mapped_column(Integer)


class Mt5Deal(UUIDMixin, Base):
    """One entry of the account's history. Written once per ticket and never changed."""

    __tablename__ = "mt5_deals"
    __table_args__ = (
        UniqueConstraint("connection_id", "ticket", name="uq_mt5_deals_ticket"),
        Index("ix_mt5_deals_time", "connection_id", "time_msc"),
    )
    connection_id: Mapped[str] = mapped_column(ForeignKey("mt5_connections.id"))
    ticket: Mapped[int] = mapped_column(BigInteger)
    order_ticket: Mapped[int] = mapped_column(BigInteger)
    position_id: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(64), default="")
    type: Mapped[str] = mapped_column(String(16))
    entry: Mapped[str] = mapped_column(String(8))
    volume: Mapped[Decimal] = mapped_column(VOLUME)
    price: Mapped[Decimal] = mapped_column(PRICE)
    commission: Mapped[Decimal] = mapped_column(MONEY)
    swap: Mapped[Decimal] = mapped_column(MONEY)
    profit: Mapped[Decimal] = mapped_column(MONEY)
    time_msc: Mapped[int] = mapped_column(BigInteger)  # UTC
    magic: Mapped[int] = mapped_column(BigInteger, default=0)
    comment: Mapped[str] = mapped_column(String(80), default="")


class Mt5HistoryRequest(UUIDMixin, Base):
    """A request for the closed bars of one symbol and timeframe, carried out by the bridge."""

    __tablename__ = "mt5_history_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed', 'expired')",
            name="ck_mt5_history_status",
        ),
        Index("ix_mt5_history_connection", "connection_id", "created_at"),
    )
    connection_id: Mapped[str] = mapped_column(ForeignKey("mt5_connections.id"))
    symbol: Mapped[str] = mapped_column(String(64))
    timeframe: Mapped[str] = mapped_column(String(3))  # M1 M5 M15 M30 H1 H4 D1
    from_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    to_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), default="queued")
    chunks_received: Mapped[int] = mapped_column(Integer, default=0)
    bars_received: Mapped[int] = mapped_column(Integer, default=0)
    bars_stored: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


MT5_ORDER_ACTIONS = (
    "market",
    "limit",
    "stop",
    "modify_position",
    "modify_order",
    "cancel_order",
    "close_position",
)
MT5_ORDER_STATUSES = ("queued", "sent", "done", "rejected", "expired", "cancelled", "unknown")
MT5_ORDER_FINAL = ("done", "rejected", "expired", "cancelled")


class Mt5Order(UUIDMixin, Base):
    """An order the app asked the bridge to carry out on a demo account (docs/29 section 12).

    The id is made here and written into the MT5 order comment (`tag`), so the order can be found
    again and is never carried out twice. A row that has finished is never edited."""

    __tablename__ = "mt5_orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'sent', 'done', 'rejected', 'expired', 'cancelled', 'unknown')",
            name="ck_mt5_orders_status",
        ),
        Index("ix_mt5_orders_connection", "connection_id", "created_at"),
        Index("ix_mt5_orders_status", "connection_id", "status"),
    )
    connection_id: Mapped[str] = mapped_column(ForeignKey("mt5_connections.id"))
    source: Mapped[str] = mapped_column(String(40), default="manual")  # or bot:<deployment id>
    action: Mapped[str] = mapped_column(String(16))
    symbol: Mapped[str] = mapped_column(String(64))
    side: Mapped[str | None] = mapped_column(String(4), nullable=True)
    volume: Mapped[Decimal | None] = mapped_column(VOLUME, nullable=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(28, 10), nullable=True)
    sl: Mapped[Decimal | None] = mapped_column(Numeric(28, 10), nullable=True)
    tp: Mapped[Decimal | None] = mapped_column(Numeric(28, 10), nullable=True)
    deviation_points: Mapped[int] = mapped_column(Integer, default=20)
    position_ticket: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    order_ticket: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tag: Mapped[str] = mapped_column(String(16))  # "AB:" + the first 12 characters of the id
    status: Mapped[str] = mapped_column(String(10), default="queued")
    reason: Mapped[str] = mapped_column(String(200), default="")
    checks_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # What the bridge reported back.
    retcode: Mapped[int | None] = mapped_column(Integer, nullable=True)
    broker_message: Mapped[str] = mapped_column(String(200), default="")
    result_order_ticket: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    result_deal_ticket: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fill_price: Mapped[Decimal | None] = mapped_column(Numeric(28, 10), nullable=True)
    filled_volume: Mapped[Decimal | None] = mapped_column(VOLUME, nullable=True)
    bridge_time_msc: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


@event.listens_for(Mt5Order, "before_update")
def _finished_orders_are_not_edited(_mapper: Any, _conn: Any, target: Mt5Order) -> None:
    """Rows are never edited after they finish (docs/29 section 12). `unknown` is not final: a
    late result or what a later check-in shows may still settle it."""
    state = inspect(target).attrs.status.history
    before = state.deleted[0] if state.deleted else (state.unchanged[0] if state.unchanged else "")
    if before in MT5_ORDER_FINAL:
        raise ValueError("a finished MT5 order is never edited")


# ---------------------------------------------------------------------------
# MT5 strategy bots (docs/29 section 13, D116).
# ---------------------------------------------------------------------------

MT5_DEPLOYMENT_STATUSES = ("stopped", "starting", "running", "paused", "error")


class Mt5Deployment(UUIDMixin, TimestampMixin, Base):
    """A pinned strategy version running on one symbol and timeframe of a demo connection.

    The rules are the immutable `StrategyVersion`; what is stored here is only where and how they
    run. Everything else (open position, trades, results) is read from the bot's own orders and
    the terminal's reports, so a restart loses nothing."""

    __tablename__ = "mt5_deployments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('stopped', 'starting', 'running', 'paused', 'error')",
            name="ck_mt5_deployments_status",
        ),
        CheckConstraint(
            "signal_source IN ('rules', 'external')", name="ck_mt5_deployments_signal_source"
        ),
        Index("ix_mt5_deployments_connection", "connection_id", "status"),
    )
    connection_id: Mapped[str] = mapped_column(ForeignKey("mt5_connections.id"))
    strategy_version_id: Mapped[str] = mapped_column(ForeignKey("strategy_versions.id"))
    label: Mapped[str] = mapped_column(String(64), default="")
    symbol: Mapped[str] = mapped_column(String(64))
    timeframe: Mapped[str] = mapped_column(String(3))  # M1 M5 M15 M30 H1 H4 D1
    sizing_method: Mapped[str] = mapped_column(String(16))  # fixed_lots | risk_percent
    sizing_value: Mapped[Decimal] = mapped_column(PRICE)
    mode: Mapped[str] = mapped_column(String(8), default="approval")  # approval | auto
    # rules: the strategy's entry rules decide. external: an outside signal asks (D155); the
    # strategy still supplies the stop, the target, the sessions and its exit rules.
    signal_source: Mapped[str] = mapped_column(String(8), default="rules")
    max_open_positions: Mapped[int] = mapped_column(Integer, default=1)
    max_trades_per_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    daily_loss_limit: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    on_stop: Mapped[str] = mapped_column(String(8), default="keep")  # keep | close
    status: Mapped[str] = mapped_column(String(10), default="stopped")
    status_note: Mapped[str] = mapped_column(String(200), default="")
    bars_needed: Mapped[int] = mapped_column(Integer, default=0)
    warmup_request_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_bar_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gap_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gap_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gap_request_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Mt5Decision(UUIDMixin, Base):
    """What a bot decided at one closed bar. One row per deployment and bar: the unique key is
    what stops a restart or a repeated bar from entering twice."""

    __tablename__ = "mt5_decisions"
    __table_args__ = (
        UniqueConstraint("deployment_id", "bar_ts", name="uq_mt5_decisions_bar"),
        Index("ix_mt5_decisions_deployment", "deployment_id", "bar_ts"),
    )
    deployment_id: Mapped[str] = mapped_column(ForeignKey("mt5_deployments.id"))
    bar_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # the bar's opening time
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(String(200), default="")
    values_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    order_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    approval_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Mt5Approval(UUIDMixin, Base):
    """An order a bot in approval mode wants to send. It waits 60 seconds for the owner and is
    then dropped. The order itself is made, and every check run, only when it is approved."""

    __tablename__ = "mt5_approvals"
    __table_args__ = (Index("ix_mt5_approvals_status", "connection_id", "status"),)
    connection_id: Mapped[str] = mapped_column(ForeignKey("mt5_connections.id"))
    deployment_id: Mapped[str] = mapped_column(ForeignKey("mt5_deployments.id"))
    decision_id: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(8))  # enter | exit
    plan_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(10), default="waiting")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Mt5BotEvent(UUIDMixin, Base):
    """Something that happened to a bot outside a bar decision: started, paused, a gap, a position
    closed at the broker. One row per deployment, kind and order."""

    __tablename__ = "mt5_bot_events"
    __table_args__ = (
        UniqueConstraint("deployment_id", "kind", "order_id", name="uq_mt5_bot_events_once"),
        Index("ix_mt5_bot_events_deployment", "deployment_id", "at"),
    )
    deployment_id: Mapped[str] = mapped_column(ForeignKey("mt5_deployments.id"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(24))
    text: Mapped[str] = mapped_column(String(200), default="")
    order_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Mt5Signal(UUIDMixin, Base):
    """An outside signal for an MT5 bot (D155): a request to enter or exit, decided at the close of
    the bar it arrived in. It names no symbol, price or size; those are the bot's own."""

    __tablename__ = "mt5_signals"
    __table_args__ = (
        UniqueConstraint("deployment_id", "dedupe_key", name="uq_mt5_signals_once"),
        CheckConstraint(
            "action IN ('ENTER_LONG', 'ENTER_SHORT', 'EXIT')", name="ck_mt5_signals_action"
        ),
        CheckConstraint(
            "status IN ('queued', 'taken', 'not_taken', 'expired', 'replaced')",
            name="ck_mt5_signals_status",
        ),
        Index("ix_mt5_signals_deployment", "deployment_id", "status", "received_at"),
    )
    deployment_id: Mapped[str] = mapped_column(ForeignKey("mt5_deployments.id"))
    action: Mapped[str] = mapped_column(String(12))
    source: Mapped[str] = mapped_column(String(16))  # telegram
    dedupe_key: Mapped[str] = mapped_column(String(80))
    note: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(10), default="queued")
    detail: Mapped[str] = mapped_column(String(200), default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


class LoginReminderSend(UUIDMixin, Base):
    """One Flattrade login reminder (or the day's "connected" message) sent, per IST trading day
    and slot, so a restart never sends it again (I-2)."""

    __tablename__ = "login_reminder_sends"
    __table_args__ = (
        UniqueConstraint("day", "slot", name="uq_login_reminder_sends_day_slot"),
        CheckConstraint(
            "slot = 'connected' OR slot LIKE '__:__'", name="ck_login_reminder_sends_slot"
        ),
    )
    day: Mapped[date] = mapped_column(Date)  # IST trading day
    slot: Mapped[str] = mapped_column(String(16))  # "HH:MM" (IST) or "connected"
    sent_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))


OF_PRICE = Numeric(24, 8)
OF_QTY = Numeric(28, 8)


class OfInstrument(UUIDMixin, Base):
    """A contract the OrderFlow feed recorded. Stored figures are whole ticks and lot steps, so a
    contract whose tick or step size changes gets a new row and old figures keep their meaning."""

    __tablename__ = "of_instruments"
    __table_args__ = (
        UniqueConstraint(
            "venue", "symbol", "tick_size", "step_size", name="uq_of_instruments_grid"
        ),
    )
    venue: Mapped[str] = mapped_column(String(32))
    symbol: Mapped[str] = mapped_column(String(32))
    instrument_type: Mapped[str] = mapped_column(String(16))
    base_asset: Mapped[str] = mapped_column(String(16))
    quote_asset: Mapped[str] = mapped_column(String(16))
    tick_size: Mapped[Decimal] = mapped_column(OF_PRICE)
    step_size: Mapped[Decimal] = mapped_column(OF_QTY)
    contract_multiplier: Mapped[Decimal] = mapped_column(OF_QTY)
    data_source: Mapped[str] = mapped_column(String(32))
    simulated: Mapped[bool] = mapped_column(Boolean)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OfRecording(UUIDMixin, Base):
    """One unbroken run of the recorder. `interrupted`: the server stopped without closing it."""

    __tablename__ = "of_recording_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('recording', 'ended', 'interrupted', 'failed')",
            name="ck_of_recording_sessions_status",
        ),
        Index("ix_of_recording_sessions_instrument", "instrument_id", "started_at"),
    )
    instrument_id: Mapped[str] = mapped_column(ForeignKey("of_instruments.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="recording")
    end_reason: Mapped[str] = mapped_column(String(200), default="")
    format_version: Mapped[int] = mapped_column(Integer)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)  # clean-up leaves it alone


class OfFile(UUIDMixin, Base):
    """One Parquet file of raw events. `complete` is false for a file saved after a crash."""

    __tablename__ = "of_files"
    __table_args__ = (
        CheckConstraint("kind IN ('depth', 'trade', 'snapshot')", name="ck_of_files_kind"),
        UniqueConstraint("path", name="uq_of_files_path"),
        Index("ix_of_files_session", "session_id", "kind", "first_ms"),
    )
    session_id: Mapped[str] = mapped_column(ForeignKey("of_recording_sessions.id"))
    kind: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(255))  # below the data folder
    first_ms: Mapped[int] = mapped_column(BigInteger)  # exchange time, UTC ms
    last_ms: Mapped[int] = mapped_column(BigInteger)
    first_id: Mapped[int] = mapped_column(BigInteger)
    last_id: Mapped[int] = mapped_column(BigInteger)
    rows: Mapped[int] = mapped_column(Integer)
    bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    complete: Mapped[bool] = mapped_column(Boolean)


class OfMinute(Base):
    """Trades of one minute, in all and per price. A minute without a trade has no row. The venue
    numbers its trades, so `first_id` and `last_id` show whether any are missing."""

    __tablename__ = "of_minutes"
    __table_args__ = (Index("ix_of_minutes_session", "session_id"),)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("of_instruments.id"), primary_key=True)
    start_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("of_recording_sessions.id"), primary_key=True
    )
    open: Mapped[int] = mapped_column(BigInteger)  # prices in ticks
    high: Mapped[int] = mapped_column(BigInteger)
    low: Mapped[int] = mapped_column(BigInteger)
    close: Mapped[int] = mapped_column(BigInteger)
    buy: Mapped[int] = mapped_column(BigInteger)  # quantities in lot steps
    sell: Mapped[int] = mapped_column(BigInteger)
    trades: Mapped[int] = mapped_column(Integer)
    first_id: Mapped[int] = mapped_column(BigInteger)
    last_id: Mapped[int] = mapped_column(BigInteger)
    levels: Mapped[bytes] = mapped_column(LargeBinary)  # (tick, bought, sold) as 64-bit integers


class OfHeatmapMinute(Base):
    """Resting quantity of one minute, packed (app/orderflow/packing.py)."""

    __tablename__ = "of_heatmap_minutes"
    __table_args__ = (Index("ix_of_heatmap_minutes_session", "session_id"),)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("of_instruments.id"), primary_key=True)
    start_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("of_recording_sessions.id"), primary_key=True
    )
    known_seconds: Mapped[int] = mapped_column(Integer)  # of 60; the others had no proven book
    seconds: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)  # dropped first
    summary: Mapped[bytes] = mapped_column(LargeBinary)  # average and largest over the minute


class OfQualityEvent(Base):
    """A fault of the feed or the recorder during a recording."""

    __tablename__ = "of_quality_events"
    session_id: Mapped[str] = mapped_column(
        ForeignKey("of_recording_sessions.id"), primary_key=True
    )
    number: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(24))
    detail: Mapped[str] = mapped_column(String(300))
    state: Mapped[str] = mapped_column(String(10))
    started_ms: Mapped[int] = mapped_column(BigInteger)
    ended_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    from_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    to_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    repeats: Mapped[int] = mapped_column(Integer, default=0)


class OfRun(UUIDMixin, TimestampMixin, Base):
    """Paper trades of one strategy version on order flow (D151): live, or over a recorded time.
    Its money is the contract's quote currency, apart from every INR account."""

    __tablename__ = "of_runs"
    __table_args__ = (
        CheckConstraint("kind IN ('paper', 'backtest')", name="ck_of_runs_kind"),
        CheckConstraint(
            "status IN ('running', 'closing', 'ended', 'cancelled', 'failed')",
            name="ck_of_runs_status",
        ),
        Index("ix_of_runs_user", "user_id", "created_at"),
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    strategy_version_id: Mapped[str] = mapped_column(ForeignKey("strategy_versions.id"))
    kind: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default="running")
    message: Mapped[str] = mapped_column(String(300), default="")
    instrument_id: Mapped[str] = mapped_column(String(80))  # venue:symbol
    contract: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )  # as it was at the start: tick, lot step, currency, simulated or not
    settings: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    from_ms: Mapped[int] = mapped_column(BigInteger)
    to_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    done_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # a backtest's progress
    state: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True
    )  # app/orderflow/paper.py State
    result: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OfRunTrade(Base):
    """A finished paper trade. One bar can open only one, so a signal is never traded twice."""

    __tablename__ = "of_run_trades"
    __table_args__ = (UniqueConstraint("run_id", "signal_ms", name="uq_of_run_trades_signal"),)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("of_runs.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    side: Mapped[str] = mapped_column(String(5))
    qty: Mapped[Decimal] = mapped_column(OF_QTY)
    signal_ms: Mapped[int] = mapped_column(BigInteger)  # the end of the bar that decided
    entry_ms: Mapped[int] = mapped_column(BigInteger)
    entry_price: Mapped[Decimal] = mapped_column(OF_PRICE)
    exit_ms: Mapped[int] = mapped_column(BigInteger)
    exit_price: Mapped[Decimal] = mapped_column(OF_PRICE)
    exit_reason: Mapped[str] = mapped_column(String(100))
    stop: Mapped[Decimal] = mapped_column(OF_PRICE)
    target: Mapped[Decimal | None] = mapped_column(OF_PRICE, nullable=True)
    gross: Mapped[Decimal] = mapped_column(OF_QTY)
    fees: Mapped[Decimal] = mapped_column(OF_QTY)
    funding: Mapped[Decimal] = mapped_column(OF_QTY)
    net: Mapped[Decimal] = mapped_column(OF_QTY)
    spread_cost: Mapped[Decimal] = mapped_column(OF_QTY)
    slippage_cost: Mapped[Decimal] = mapped_column(OF_QTY)
    worst: Mapped[Decimal] = mapped_column(OF_QTY)
    best: Mapped[Decimal] = mapped_column(OF_QTY)
    unseen_ms: Mapped[int] = mapped_column(BigInteger)
    entry_features: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )
    exit_features: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )


class OfRunNote(Base):
    """An entry the risk check refused, or something about the data of a run."""

    __tablename__ = "of_run_notes"
    run_id: Mapped[str] = mapped_column(
        ForeignKey("of_runs.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    at_ms: Mapped[int] = mapped_column(BigInteger)
    rule: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(String(300))


class IndiaOrderflowWatch(Base):
    """One name on an owner's Indian order-flow watch list (IOF-034). No contract is stored: which
    future and strikes it means is worked out each day."""

    __tablename__ = "india_orderflow_watch"
    __table_args__ = (
        CheckConstraint("exchange IN ('NSE', 'BSE')", name="ck_india_of_watch_exchange"),
        CheckConstraint("strikes_around BETWEEN 0 AND 5", name="ck_india_of_watch_strikes"),
        CheckConstraint("option_expiries BETWEEN 1 AND 3", name="ck_india_of_watch_expiries"),
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    underlying: Mapped[str] = mapped_column(String(50), primary_key=True)
    exchange: Mapped[str] = mapped_column(String(4))
    position: Mapped[int] = mapped_column(Integer)
    future: Mapped[bool] = mapped_column(Boolean)
    next_future: Mapped[bool] = mapped_column(Boolean)
    strikes_around: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None: no options
    option_expiries: Mapped[int] = mapped_column(Integer)


class NewsEvent(UUIDMixin, Base):
    """A news or calendar event, shared by everyone on the server (N-10). What it says lives in its
    versions; `client_ref` makes a repeated create or import the same event."""

    __tablename__ = "news_events"
    client_ref: Mapped[str] = mapped_column(String(80), unique=True)
    latest_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class NewsEventVersion(Base):
    """One state of an event. Rows are only added, never changed: a correction is the next version,
    and `known_at` keeps what the app knew at an earlier moment."""

    __tablename__ = "news_event_versions"
    __table_args__ = (
        CheckConstraint("origin IN ('manual', 'import')", name="ck_news_versions_origin"),
        CheckConstraint("importance IN ('low', 'medium', 'high')", name="ck_news_versions_weight"),
        CheckConstraint(
            "status IN ('scheduled', 'released', 'reported', 'official', 'unverified', "
            "'cancelled')",
            name="ck_news_versions_status",
        ),
        CheckConstraint(
            "scheduled_at IS NOT NULL OR occurred_at IS NOT NULL", name="ck_news_versions_time"
        ),
        Index("ix_news_versions_event_at", "event_at"),
        Index("ix_news_versions_known", "event_id", "known_at"),
    )
    event_id: Mapped[str] = mapped_column(ForeignKey("news_events.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    known_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    origin: Mapped[str] = mapped_column(String(8))
    backfilled: Mapped[bool] = mapped_column(Boolean)  # recorded over a day after it happened
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(12))
    importance: Mapped[str] = mapped_column(String(6))
    country: Mapped[str] = mapped_column(String(2), default="")
    currency: Mapped[str] = mapped_column(String(3), default="")
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_date_only: Mapped[bool] = mapped_column(Boolean, default=False)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    occurred_date_only: Mapped[bool] = mapped_column(Boolean, default=False)
    event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # occurred, else scheduled
    actual: Mapped[Decimal | None] = mapped_column(Numeric(28, 8), nullable=True)
    consensus: Mapped[Decimal | None] = mapped_column(Numeric(28, 8), nullable=True)
    previous: Mapped[Decimal | None] = mapped_column(Numeric(28, 8), nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="")
    source_name: Mapped[str] = mapped_column(String(80), default="")
    source_url: Mapped[str] = mapped_column(String(500), default="")


class NewsImportBatch(UUIDMixin, Base):
    """A file that was imported. The same bytes a second time change nothing."""

    __tablename__ = "news_import_batches"
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    filename: Mapped[str] = mapped_column(String(200))
    rows: Mapped[int] = mapped_column(Integer)
    created: Mapped[int] = mapped_column(Integer)
    changed: Mapped[int] = mapped_column(Integer)
    imported_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
