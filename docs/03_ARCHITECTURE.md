# 03 — System Architecture

## 1. Style: Modular Monolith + Background Workers

One deployable backend (FastAPI) organized into clear modules with explicit interfaces, plus independently runnable background workers (ingestion, backtest jobs, paper engine loop). Split into separate services **only** when real scaling needs justify it. No Kubernetes, no microservice fleet for Phase 1.

## 2. Component Diagram

```
┌──────────────────────────────────────────────────────────────┐
│                        Frontend (React+TS)                     │
│  Dashboard · Charts · Strategy Studio · Backtest · Paper UI    │
└───────────────┬───────────────────────────┬──────────────────┘
                │ REST (HTTP)                │ WebSocket (live)
┌───────────────▼───────────────────────────▼──────────────────┐
│                      FastAPI (API layer)                       │
│   auth · accounts · instruments · candles · strategies ·       │
│   backtests · paper · risk · journal · ws-gateway              │
└───┬──────────┬──────────┬──────────┬──────────┬───────────────┘
    │          │          │          │          │
┌───▼───┐ ┌────▼────┐ ┌───▼────┐ ┌───▼────┐ ┌───▼──────┐
│ data  │ │indicator│ │strategy│ │backtest│ │  paper   │
│module │ │ engine  │ │ engine │ │ engine │ │  engine  │
└───┬───┘ └─────────┘ └───┬────┘ └───┬────┘ └───┬──────┘
    │                     │          │          │
    │              ┌──────▼──────────▼──────────▼──────┐
    │              │        risk engine (authoritative) │
    │              └────────────────────────────────────┘
    │
┌───▼─────────── Data Provider Adapters ───────────────┐
│  CSVAdapter (free) · FreeSourceAdapter · [PaidAdapter]│  ← swappable
└───────────────────────────────────────────────────────┘

Stores:  PostgreSQL (relational/truth) · Redis (cache, queues, live state)
         Parquet + object/VPS storage (historical bars)

Workers: ingestion-worker · backtest-worker · paper-engine-worker
         (Dramatiq / asyncio; Redis as broker)
```

## 3. Module Responsibilities

| Module | Purpose | Inputs | Outputs | Depends on |
|--------|---------|--------|---------|------------|
| **core** | config, logging, Decimal money types, time/session (UTC↔IST), ids | — | shared utils | — |
| **data** | provider adapters, instrument master, ingest, validation, candle API | provider feeds, CSV | normalized OHLCV, instruments | core |
| **indicators** | pure indicator functions (EMA/SMA/RSI/MACD/ATR/VWAP) | OHLCV series | indicator series | core |
| **strategy** | versioned DSL schema, validator, rule-eval engine | DSL JSON, candles+indicators | signals (entry/exit) | core, indicators |
| **backtest** | event replay, cost model, metrics, reports | strategy version + data snapshot | trades, metrics, report | strategy, data, risk |
| **paper** | order lifecycle, fill sim, positions, ledger, reconciliation | signals, live/replay data | orders/fills/positions/P&L | strategy, data, risk |
| **risk** | deterministic limits, kill switch (authoritative) | order intents, account state | approve/reject + reason | core |
| **accounts** | logical accounts, allocation, risk profiles, deployments | user config | account state | core, risk |
| **api** | REST + WS routes, auth, serialization | HTTP/WS | JSON responses, live streams | all modules |

## 4. Core Data Flow (strategy → execution)

```
historical/live candles
      │
      ▼
indicators compute ──► strategy rule-eval ──► signal (entry/exit intent)
                                                   │
                                                   ▼
                                          risk engine check  ──► REJECT (+reason, audit)
                                                   │ APPROVE
                                                   ▼
                              order intent ─► paper engine (fill sim)
                                                   │
                                                   ▼
                        fill ─► position update ─► cash ledger ─► P&L
                                                   │
                                                   ▼
                                      journal + analytics + WS push to UI
```

**Invariant:** every order intent passes the risk engine before reaching paper/live. AI (later) can only *produce signals*; it cannot touch the risk engine.

## 5. Research vs Execution Isolation

- Backtesting and (later) AI training run in **worker processes**, never inside the live paper/execution loop.
- Shared code (indicators, DSL, cost model) is imported, but runtime paths are isolated so a heavy backtest can't stall the paper engine.

## 6. Reliability & Failure Handling

- **Reconciliation:** on restart, paper engine rebuilds state from the ledger/order log (DB is truth), never blind-retries.
- **Idempotency:** order intents carry a client-generated idempotency key; DB unique constraint prevents duplicates.
- **Kill switches:** per-account + global flags in Redis + DB; checked before every order.
- **Stale-data guard:** reject signals if latest candle is older than threshold.

## 7. Technology Choices (confirmed)

| Area | Choice |
|------|--------|
| Frontend | React + TypeScript + Vite |
| UI | Tailwind CSS + shadcn/ui |
| Visual builder | React Flow |
| Charts | TradingView Lightweight Charts |
| Backend | Python + FastAPI |
| Validation | Pydantic v2 |
| ORM/migrations | SQLAlchemy 2.x + Alembic |
| DB | PostgreSQL (NUMERIC for money) |
| Cache/queues/live state | Redis |
| Historical store | Parquet on VPS disk (object storage later) |
| Data processing | Pandas (Polars optional later) |
| Background jobs | Dramatiq (asyncio workers acceptable for MVP) |
| Deployment | Docker Compose on VPS |
| Testing | Pytest + Playwright |
| CI | GitHub Actions |

Deferred (Phase 5): Prometheus, Grafana, Sentry, MLflow.

## 8. Repository Layout

```
Algo Trading/
├── docs/                      # this folder
├── backend/
│   ├── app/
│   │   ├── core/
│   │   ├── data/
│   │   ├── indicators/
│   │   ├── strategy/
│   │   ├── backtest/
│   │   ├── paper/
│   │   ├── risk/
│   │   ├── accounts/
│   │   ├── api/
│   │   └── main.py
│   ├── migrations/            # Alembic
│   ├── tests/
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   └── package.json
├── infra/
│   └── docker-compose.yml
└── .github/workflows/ci.yml
```
