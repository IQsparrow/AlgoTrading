# 01 — Product Requirements Document (PRD)

## 1. Product Summary

A personal, cloud-hosted (VPS) algorithmic trading platform for the **Indian market** (Phase 1), extensible to **global Forex** (Phase 2). It combines rule-based, visual strategy creation with optional AI assistance (later phases). The first release is **research + backtesting + paper trading only** — no live money, no AI.

## 2. Goals

- Let a single user express a trading idea visually (no code), backtest it honestly with realistic Indian costs, and paper-trade it safely.
- Correctness, safety, auditability, and realistic simulation over feature count.
- Keep the architecture swappable so free data → paid data and paper → live are additive, not rewrites.

## 3. Non-Goals (Phase 1)

- No live/real-money execution.
- No AI/ML/CV/LLM features.
- No Forex.
- No multi-user / SaaS.
- No multi-account parallel orchestration (single-user, few logical accounts is enough).

## 4. Users & Workflows

**Primary user:** the owner (you), a solo developer-trader.

**Core workflows (Phase 1):**
1. **Research:** browse instruments, view candlestick charts + indicators.
2. **Build strategy:** drag-drop nodes → versioned DSL → validate.
3. **Backtest:** run strategy over historical data → see trades + metrics report.
4. **Paper trade:** deploy a strategy to a logical paper account → watch simulated orders/fills/positions/P&L.
5. **Review:** trade journal, performance analytics, risk events.

## 5. Functional Requirements

### FR-1 Market Data
- Instrument master (equity, index, futures, options schema — F&O populated Phase 1b).
- Historical OHLCV ingestion from free/CSV sources (adapter pattern).
- Candle API with multiple timeframes (1m, 3m, 5m, 15m, 30m, 60m, 1D).
- Data validation (gaps, duplicates, out-of-range) and quality flags.

### FR-2 Indicators
- EMA, SMA, RSI, MACD, ATR, VWAP — pure, deterministic, unit-tested.
- Multi-timeframe support.

### FR-3 Visual Strategy Studio
- React Flow node canvas: instrument/timeframe, indicator inputs, comparison/crossover/threshold, AND/OR groups, entry/exit, stop/target/trailing, position sizing, session/time filters.
- Output = **versioned, validated DSL** (JSON schema). No raw user code executed.
- Strategy library + templates (EMA crossover + RSI example).

### FR-4 Backtesting
- Deterministic historical event replay (bar-by-bar, no look-ahead).
- Indian cost model: brokerage, STT, exchange txn charges, GST, SEBI fee, stamp duty, slippage.
- Metrics: net return, max drawdown, win rate, profit factor, expectancy, avg win/loss, exposure, turnover, Sharpe-like risk-adjusted.
- Reproducible: pinned data snapshot + strategy version.
- Reports: equity curve, trade list, metrics table.

### FR-5 Paper Trading
- Paper order lifecycle: new → (partial) fill → filled / rejected / cancelled.
- Fill simulation using live/replayed data + spread/slippage assumptions.
- Positions, cash ledger, realized/unrealized P&L.
- Account-level and global **kill switch**.
- Reconciliation after restart.

### FR-6 Accounts & Risk
- Logical accounts: name, market, mode (paper), base currency (INR), capital allocation, enabled/disabled, risk profile, allowed instruments, assigned strategies.
- Deterministic risk engine: max order qty/notional, max open positions, per-trade & daily loss limits, instrument allowlist, stale-data check, duplicate-order prevention, kill switches.

### FR-7 Web UI
- Dark theme, desktop-first, responsive.
- Clear market/account/mode indicators (PAPER badge always visible).
- Screens (MVP subset): Dashboard, Market Research + Charts, Strategy Studio, Strategy Library, Backtesting + Report, Paper Terminal, Accounts, Orders/Positions, Analytics, Trade Journal, Risk Config, Audit/Notifications.

## 6. Non-Functional Requirements

- **Accuracy:** Decimal money math; UTC storage + IST session context.
- **Reproducibility:** backtests pinned to data snapshot + strategy version.
- **Reliability:** reconciliation + kill switch; no blind retries.
- **Security:** single-user auth, secrets in env/secret store, audit log.
- **Maintainability:** modular monolith, clean module interfaces, typed (Pydantic + TS).
- **Testability:** unit tests for indicators/DSL/cost model; integration tests for backtest/paper; E2E for key flows.
- **Portability:** runs via Docker Compose on a modest VPS.

## 7. Acceptance Criteria (Phase 1 "done")

- [ ] Can ingest historical data for ≥1 index + a set of equities.
- [ ] Charts render candles + at least EMA/RSI.
- [ ] Can build the EMA-crossover + RSI example strategy visually and save a versioned DSL.
- [ ] Backtest produces a trade list + metrics with itemized Indian costs.
- [ ] Paper trade runs the strategy, produces orders/fills/positions/P&L with a working kill switch.
- [ ] Risk limits reject orders that violate configured constraints.
- [ ] All money values are Decimal; no float leakage in money paths (test-enforced).
