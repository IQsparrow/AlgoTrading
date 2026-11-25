# 12 — Learning Roadmap (linked to implementation)

Learn each topic while building the milestone that needs it — learning and building progress together.

## M1 Foundation
- **Engineering:** Python project structure, Git workflow, FastAPI basics, Docker Compose, Pytest, PostgreSQL + SQLAlchemy/Alembic.
- **Trading:** Indian market structure — NSE/BSE, SEBI, brokers, clearing; order types, bid/ask, spread, liquidity.

## M2 Market Data
- **Engineering:** REST API design, data ingestion, Pandas, Parquet, time zones (UTC/IST), data validation.
- **Trading:** OHLC, candlesticks, timeframes, gaps; instrument/contract master, lot/tick size.

## M3 Indicators
- **Trading/Math:** EMA vs SMA, RSI, MACD, ATR, VWAP — formulas + meaning; support/resistance, volume.
- **Engineering:** writing pure, testable numeric functions; reference-value testing.

## M4 Strategy Studio
- **Engineering:** JSON Schema/Pydantic validation, tree interpreters, React + TypeScript, React Flow.
- **Trading:** market structure (HH/HL/LH/LL), trend vs range, strategy design, crossovers/thresholds.

## M5 Backtesting
- **Trading:** position sizing, risk per trade, slippage, Indian cost components (STT/GST/stamp/brokerage).
- **Quant:** backtest metrics (drawdown, profit factor, expectancy, Sharpe); look-ahead/overfitting/survivorship bias; out-of-sample + walk-forward.

## M6 Paper Trading
- **Engineering:** event-driven state machines, WebSockets, reconciliation, idempotency.
- **Trading:** order lifecycle, fills, positions, P&L, mark-to-market.

## Phase 1b — F&O
- **Trading:** futures mechanics, expiry/rollover; options basics, strikes, Greeks (Delta/Gamma/Theta/Vega/Rho), IV.

## Phase 2 — Forex
- **Trading:** currency pairs, pips, lots, spreads, sessions (Sydney/Tokyo/London/NY).

## Phase 3 — AI
- **AI:** statistics/probability, feature engineering, classical ML (sklearn/XGBoost), time-series evaluation, walk-forward, LLM prompting + validation, drift/monitoring, explainability.

## Phase 4 — Live
- **Compliance/Eng:** SEBI 2026 algo rules (static IP, OAuth, 2FA, order tagging), broker API auth, robust error/disconnect handling.

## Phase 5 — Hardening
- **Ops:** observability (Prometheus/Grafana/Sentry), backups/restore, DR, load/soak testing, runbooks.

> Each milestone: pick the linked topics, learn just enough to implement, reinforce by building + testing.
