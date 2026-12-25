"""Prepare a Forex backtest on a broker's symbol (docs/29 section 11.4, D130).

One source per series (D63): a broker run reads only `fx_mt5` bars of one connection. The bars hold
the mid price and the stored spread (price units); a buy fills at mid + half the spread and a sell
at mid - half the spread. Profit and swap follow the symbol's own calculation and swap modes
(`app.fx.broker`). Conversion to the account currency uses stored bars of a broker symbol that links
the two currencies, never the built-in sample rates, and only bars known at the trade time.

Everything that cannot be done exactly is refused with a message that says what to load or change:
an unsupported mode, a bar with no spread, a currency with no stored conversion bars.
"""

from __future__ import annotations

import bisect
import hashlib
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.backtest.service import BacktestParams, BacktestRefused, PreparedRun, _quality_gate
from app.core.errors import NotFoundError
from app.core.time import as_utc
from app.data.timeframes import INTERVAL_SECONDS
from app.db.models import Candle, Instrument, Mt5Connection, Mt5Symbol, StrategyVersion, User
from app.fx.backtest import FxBar, FxSimConfig
from app.fx.backtest_service import _options, _rows, assemble_run
from app.fx.broker import (
    RATE_MODES,
    BrokerSymbolRefused,
    BrokerTerms,
    terms_from_symbol,
)
from app.fx.costs import FxCostModel
from app.fx.math import PairTerms, Rates
from app.mt5 import MT5_EXCHANGE, MT5_SOURCE
from app.mt5.history import TIMEFRAMES
from app.strategies.checks_v15 import refuse_backtest_only, refuse_signal_model
from app.strategies.dsl import StrategyDSL
from app.strategies.orderflow import refuse_orderflow

BROKER_BADGE = "MT5-BROKER-DATA"
# A conversion bar older than this (a weekend plus a day) is too stale to use: the run is refused.
MAX_STALE = timedelta(days=3)
ZERO = Decimal("0")
STORE_TO_BRIDGE = {store: name for name, (store, _) in TIMEFRAMES.items()}


def _bridge_timeframe(store_timeframe: str) -> str:
    return STORE_TO_BRIDGE.get(store_timeframe, store_timeframe)


def series_of(db: Session, user: User, instrument: Instrument) -> tuple[Mt5Connection, Mt5Symbol]:
    """The connection and the symbol a stored series belongs to. Another user's connection is
    `not found`, the same answer as a missing one."""
    row = (
        db.get(Mt5Connection, instrument.instrument_token) if instrument.instrument_token else None
    )
    if row is None or row.user_id != user.id:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument.id})
    symbol = db.scalar(
        select(Mt5Symbol).where(
            Mt5Symbol.connection_id == row.id, Mt5Symbol.name == instrument.symbol
        )
    )
    if symbol is None:
        raise BacktestRefused(
            f"{instrument.symbol} is no longer on this connection's symbol list; "
            "sync the symbols from Forex > Markets"
        )
    return row, symbol


def series_instrument(db: Session, connection_id: str, name: str) -> Instrument | None:
    return db.scalar(
        select(Instrument).where(
            Instrument.exchange == MT5_EXCHANGE,
            Instrument.instrument_token == connection_id,
            Instrument.symbol == name,
        )
    )


class BrokerConversion:
    """Mid prices of broker symbols that link a currency to the account currency. `at(ts)` gives
    each symbol's price known at `ts`: the close of the last bar that had closed by then, or the
    open of the bar that is still forming. No later bar is ever read. Rates are keyed by the
    symbol's base and profit currency (`USDJPY`), so `app.fx.math.convert` reads them directly."""

    def __init__(self, interval: timedelta) -> None:
        self.interval = interval
        self.times: dict[str, list[datetime]] = {}
        self.opens: dict[str, list[Decimal]] = {}
        self.closes: dict[str, list[Decimal]] = {}
        self.used: list[dict[str, Any]] = []
        self.digest = hashlib.sha256()

    def add(self, key: str, symbol: str, currencies: tuple[str, str], rows: list[Candle]) -> None:
        self.times[key] = [as_utc(r.ts_utc) for r in rows]
        self.opens[key] = [r.open for r in rows]
        self.closes[key] = [r.close for r in rows]
        for r in rows:
            line = f"{symbol},{as_utc(r.ts_utc).isoformat()},{r.open},{r.close}\n"
            self.digest.update(line.encode())
        self.used.append(
            {"symbol": symbol, "links": list(currencies), "bars": len(rows), "source": MT5_SOURCE}
        )

    def at(self, ts: datetime) -> Rates:
        rates: dict[str, Decimal] = {}
        for key, times in self.times.items():
            index = bisect.bisect_right(times, ts) - 1
            if index < 0:
                continue
            closed = times[index] + self.interval <= ts
            rates[key] = (self.closes if closed else self.opens)[key][index]
        return rates

    def covers(self, key: str, probes: list[datetime]) -> datetime | None:
        """The first probe time with no usable bar, or None when every probe has one."""
        times = self.times[key]
        for ts in probes:
            index = bisect.bisect_right(times, ts) - 1
            if index < 0:
                return ts
            if ts - (times[index] + self.interval) > MAX_STALE:
                return ts
        return None


def _linking_symbols(db: Session, row: Mt5Connection, ccy: str, account: str) -> list[Mt5Symbol]:
    return list(
        db.scalars(
            select(Mt5Symbol)
            .where(
                Mt5Symbol.connection_id == row.id,
                Mt5Symbol.calc_mode.in_(RATE_MODES),
                Mt5Symbol.currency_base.in_((ccy, account)),
                Mt5Symbol.currency_profit.in_((ccy, account)),
                Mt5Symbol.currency_base != Mt5Symbol.currency_profit,
            )
            .order_by(Mt5Symbol.active.desc(), Mt5Symbol.name)
        )
    )


def _conversion_rows(
    db: Session, instrument: Instrument, timeframe: str, first: datetime, to_ts: datetime
) -> list[Candle]:
    return list(
        db.scalars(
            select(Candle)
            .where(
                Candle.instrument_id == instrument.id,
                Candle.timeframe == timeframe,
                Candle.ts_utc >= first,
                Candle.ts_utc <= as_utc(to_ts),
            )
            .order_by(Candle.ts_utc.asc())
        ).all()
    )


def build_conversion(
    db: Session,
    row: Mt5Connection,
    *,
    needed: dict[str, str],
    account_ccy: str,
    timeframe: str,
    probes: list[datetime],
    to_ts: datetime,
) -> BrokerConversion:
    """Pick, for each currency in `needed` (currency -> why it is needed), a stored symbol that
    links it to the account currency, and check its bars cover the whole window. Refuses with the
    name of the symbol whose history must be loaded first."""
    interval = timedelta(seconds=INTERVAL_SECONDS[timeframe])
    conversion = BrokerConversion(interval)
    first = probes[0] - MAX_STALE - interval
    label = _bridge_timeframe(timeframe)
    for ccy in sorted(needed):
        candidates = _linking_symbols(db, row, ccy, account_ccy)
        if not candidates:
            raise BacktestRefused(
                f"no symbol on this connection links {ccy} and {account_ccy}, which is needed "
                f"to convert {needed[ccy]} to {account_ccy}; "
                "choose another account currency or another symbol",
                details={"currency": ccy, "account_currency": account_ccy},
            )
        best: tuple[Mt5Symbol, Instrument, list[Candle]] | None = None
        for symbol in candidates:
            instrument = series_instrument(db, row.id, symbol.name)
            if instrument is None:
                continue
            rows = _conversion_rows(db, instrument, timeframe, first, to_ts)
            if not rows:
                continue
            key = symbol.currency_base + symbol.currency_profit
            trial = BrokerConversion(interval)
            trial.add(key, symbol.name, (symbol.currency_base, symbol.currency_profit), rows)
            if trial.covers(key, probes) is None:
                best = (symbol, instrument, rows)
                break
        if best is None:
            name = candidates[0].name
            raise BacktestRefused(
                f"no stored {label} bars of a symbol linking {ccy} and {account_ccy} cover "
                f"{probes[0].isoformat()} to {probes[-1].isoformat()}. Load {label} history for "
                f"{name} from Forex > Markets first (it converts {needed[ccy]} to {account_ccy}).",
                details={
                    "symbol": name,
                    "timeframe": label,
                    "currency": ccy,
                    "account_currency": account_ccy,
                    "from": probes[0].isoformat(),
                    "to": probes[-1].isoformat(),
                },
            )
        symbol, _, rows = best
        conversion.add(
            symbol.currency_base + symbol.currency_profit,
            symbol.name,
            (symbol.currency_base, symbol.currency_profit),
            rows,
        )
    return conversion


def _needed_currencies(terms: BrokerTerms, model: FxCostModel, account_ccy: str) -> dict[str, str]:
    """Currencies the run must convert to the account currency, each with what it is for."""
    needed: dict[str, str] = {terms.profit_currency: "profit and spread"}
    swap_ccy = terms.swap_currency()
    if swap_ccy is not None:
        needed.setdefault(swap_ccy, "swap")
    if model.commission_per_lot > 0:
        needed.setdefault(model.commission_currency, "commission")
    needed.pop(account_ccy, None)
    return needed


def prepare_broker_backtest(
    db: Session,
    user: User,
    params: BacktestParams,
    version: StrategyVersion,
    dsl: StrategyDSL,
    instrument: Instrument,
) -> PreparedRun:
    refuse_backtest_only(dsl, "the Forex simulator")
    refuse_signal_model(dsl, "the Forex simulator")
    refuse_orderflow(dsl, "the Forex simulator")
    row, symbol = series_of(db, user, instrument)
    account = row.account_json or {}
    deposit = str(account.get("currency") or "").upper()
    if not deposit or not account.get("leverage"):
        raise BacktestRefused(
            "this connection has not reported its account currency and leverage yet; "
            "let the bridge check in once"
        )
    options = _options(
        params.fx, default_currency=deposit, default_leverage=Decimal(str(account["leverage"]))
    )
    account_ccy: str = options["account_currency"]
    model: FxCostModel = options["cost_model"]
    if model.spread_pips is not None:
        raise BacktestRefused(
            "a broker symbol is backtested with the spread stored on each bar; "
            "cost_model.spread_pips cannot be set"
        )
    if model.swap_long_pips != 0 or model.swap_short_pips != 0:
        raise BacktestRefused(
            "swap of a broker symbol comes from the symbol's own settings; "
            "cost_model swap values cannot be set"
        )
    try:
        terms = terms_from_symbol(symbol, deposit)
    except BrokerSymbolRefused as exc:
        raise BacktestRefused(exc.message, details=exc.details) from exc

    timeframe = dsl.context.timeframe
    label = _bridge_timeframe(timeframe)
    from_ts = as_utc(params.from_ts)
    rows = _rows(db, instrument.id, timeframe, params.to_ts)
    if not any(as_utc(r.ts_utc) >= from_ts for r in rows):
        raise BacktestRefused(
            f"no stored {label} bars of {symbol.name} in the requested range; "
            "load history from Forex > Markets first",
            details={"symbol": symbol.name, "timeframe": label},
        )
    flag_counts = _quality_gate(rows, from_ts)
    in_range = [r for r in rows if as_utc(r.ts_utc) >= from_ts]
    unpriced = [r for r in in_range if r.spread is None]
    if unpriced:
        raise BacktestRefused(
            f"{len(unpriced)} stored bar(s) of {symbol.name} have no spread (first at "
            f"{as_utc(unpriced[0].ts_utc).isoformat()}); a broker symbol is never backtested "
            "with an assumed spread",
            details={"symbol": symbol.name, "bars_without_spread": len(unpriced)},
        )

    interval = timedelta(seconds=INTERVAL_SECONDS[timeframe])
    probes = [as_utc(r.ts_utc) for r in in_range]
    probes.append(probes[-1] + interval)
    needed = _needed_currencies(terms, model, account_ccy)
    conversion = build_conversion(
        db,
        row,
        needed=needed,
        account_ccy=account_ccy,
        timeframe=timeframe,
        probes=probes,
        to_ts=params.to_ts,
    )

    bars = [
        FxBar(as_utc(r.ts_utc), r.open, r.high, r.low, r.close, r.volume, r.spread) for r in rows
    ]
    config = FxSimConfig(
        terms=PairTerms(
            symbol=terms.name,
            base=terms.currency_base,
            quote=terms.currency_profit,
            pip_size=terms.pip_size,
            contract_size=terms.contract_size,
        ),
        account_ccy=account_ccy,
        initial_capital=params.initial_capital,
        cost_model=model,
        typical_spread_pips=ZERO,  # never used: a broker run has no assumed spread
        tick=terms.point,
        interval=interval,
        leverage=options["leverage"],
        max_lots=options["max_lots"],
        flatten_before_weekend=options["flatten_before_weekend"],
        stop_out_level=options["stop_out_level"],
        broker=terms,
    )
    settings = terms.public()
    return assemble_run(
        params=params,
        version=version,
        dsl=dsl,
        instrument=instrument,
        rows=rows,
        bars=bars,
        flag_counts=flag_counts,
        timeframe=timeframe,
        model=model,
        account_ccy=account_ccy,
        terms=config.terms,
        config=config,
        conversion=conversion,
        badge=BROKER_BADGE,
        snapshot_extra={
            "source": MT5_SOURCE,
            "connection_id": row.id,
            "symbol": symbol.name,
            "symbol_settings": settings,
            "conversion_symbols": conversion.used,
        },
        config_extra={
            "source": MT5_SOURCE,
            "connection_id": row.id,
            "calc_mode": f"{terms.calc_mode} {terms.calc_name}",
            "swap_mode": f"{terms.swap_mode} {terms.swap_name}",
            "spread_rule": "fills at mid +/- half the stored bar spread",
            "swap_rule": (
                "per night held; the 17:00 New York rollover; Wednesday's counts three nights"
            ),
            "profit_currency": terms.profit_currency,
            "account_currency_of_connection": deposit,
        },
    )
