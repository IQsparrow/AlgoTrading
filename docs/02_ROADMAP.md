# 02 — MVP Scope & Release Roadmap

## Principle

Build the trading foundation first (data → indicators → strategy → backtest → paper → risk). Add F&O, Forex, AI, and live execution only after the foundation is reliable. Each milestone has acceptance criteria and tests.

## Phase 1 — Indian MVP (paper only, no AI)

| Milestone | Deliverable | Acceptance |
|-----------|-------------|------------|
| **M1 Foundation** | Repo, FastAPI + React skeleton, Postgres + Alembic, Redis, Docker Compose (VPS-ready), single-user auth, Pytest + CI | `docker compose up` runs; health endpoints green; auth works; CI passes |
| **M2 Market Data** | Instrument master (F&O-capable schema), CSV/free-source ingest adapter, data validation, candle API, chart UI + **chart navigation (pan/zoom/crosshair/timeframe/go-to-date)** (docs/16) | Ingest ≥1 index + N equities; candles queryable; charts render; navigation works |
| **M3 Indicators** | EMA, SMA, RSI, MACD, ATR, VWAP (pure, tested) + multi-timeframe + **Bar Replay (step/play/pause/speed, no look-ahead)** (docs/16) | Unit tests pass; indicators overlay; replay steps fwd/back with no look-ahead |
| **M4 Strategy Studio** | React Flow builder, versioned DSL schema, validator, rule-eval engine, templates + **replay strategy markers** (docs/16) | Build + save EMA-cross+RSI; invalid rejected; markers render bar-by-bar in replay |

| **M5 Backtesting** | Event replay, Indian cost model, metrics, report UI | Backtest reproduces identical results on rerun; costs itemized; no look-ahead |
| **M6 Paper Trading** | Order lifecycle, fill sim, positions, ledger, kill switch, reconciliation, terminal UI | Deployed strategy generates paper trades; kill switch halts; survives restart |

**Phase 1 exit = all Phase 1 PRD acceptance criteria met.**

## Phase 1b — F&O Enablement

- Instrument master populated for futures & options (expiry, strike, lot size).
- Contract rollover + expiry handling in backtest/paper.
- Options: strike chains, basic Greeks (Delta/Gamma/Theta/Vega/Rho), IV model.
- F&O cost model (margin, STT differences, lot-based sizing).

## Phase 1b-d — Live Paper Trading for F&O (sub-phase, before Phase 2)

- Live market data (Flattrade Pi Connect) with paper fills only. No real orders (D75).
- Daily browser login, daily NFO scrip master, real-tick bars, real option premiums, paper-live deployments during NSE hours, live safety halts.
- Plan and open decisions: docs/20_LIVE_PAPER_PLAN.md (D73 to D76).

## Phase 2 — Global Forex (simulation only)

- Forex pair master, sessions, pip/lot/contract-size math.
- Bid/ask spread-aware charts + fill simulation.
- Reuse backtest/paper/risk engines with Forex cost model.
- **Simulation only** — no real-money Forex.

## Phase 3 — AI Research (highest value first)

1. **LLM assistant** (first): idea → draft DSL, explain-why-signal, summarize backtests. Human-reviewed, validated, versioned before deploy.
2. Classical ML: regime classification, signal scoring (as validated inputs only).
3. Deep learning / CV: research-only, gated.
- AI never bypasses the risk engine.

## Phase 4 — Gated Indian Live Execution

- Choose one broker; verify API + **SEBI 2026** requirements (static IP, OAuth, 2FA, order tagging, possible exchange registration).
- Integrate auth, live data, order lifecycle.
- Test rejection/partial-fill/disconnect/reconciliation thoroughly.
- Enable live only after explicit readiness checklist + controlled validation.

## Phase 5 — Production Hardening

- Security review, backups + restore tests, monitoring/alerts (Prometheus/Grafana/Sentry), load/soak tests, DR, deployment rollback, runbooks.

## Dependency Order

```
M1 → M2 → M3 → M4 → M5 → M6  (Phase 1)
           ↘ (F&O schema ready) ↘
M6 done → Phase 1b (F&O) → Phase 1b-d (live paper F&O) → Phase 2 (Forex) → Phase 3 (AI) → Phase 4 (Live) → Phase 5
```
