## 17. Current architecture

A **modular monolith** already: one FastAPI process, one database, one React app. Modules are folders, but boundaries are soft. Markets are told apart by strings, and each execution path has its own loop and risk rules.

## 03. Technology stack

| Layer | Technology | Current use | Concern |
|---|---|---|---|
| Frontend | React, TypeScript, Vite | All screens | One 1.29 MB bundle; no error boundary |
| Charting | lightweight-charts 4.2 | Three chart panes | Repeated wiring |
| Graph view | reactflow | Read-only strategy graph | Heavy for a view |
| State | Local React state and `localStorage` | No state library | Journal notes and watchlists live only in the browser |
| Backend | FastAPI, Pydantic; Python 3.11 in Docker | 40 routers, about 250 routes | Local Python is 3.14 |
| Database | PostgreSQL, SQLAlchemy, Alembic | 59 tables, 29 migrations | Unbounded growth |
| Cache | Redis in compose | **Not used by any code** ✔ | Remove or use |
| Real-time | Polling; WebSocket for order flow; Flattrade and Binance sockets | | Many hand-written polls |
| AI | Anthropic only | Draft, explain, parse, analyst | Needs your key |
| Trading links | Flattrade, MT5 Expert Advisor, Binance (public), Upstox | See §09 | |
| Infrastructure | Docker Compose, nginx, GitHub Actions | Dev, prod override, sample copy | See §14 |
| Testing | pytest, Vitest | 2,212 backend, 1,388 frontend | No Postgres in CI, no end-to-end |


## 04. Repository structure

```
backend/app/
  api/            HTTP and WebSocket routes (one file per area)
  core/           settings, security, money, time, sessions
  db/             all 59 tables in one models.py
  data/           candle ingest, resampling, synthetic and CSV adapters
  brokers/        broker contract, registry, encrypted connections
  live/           Flattrade feed, live paper runner, tick recorder
  market/         heatmap, movers, older order flow
  fno/  options/  contracts, lots, margin, rates; option pricing
  fx/             Forex sample pairs and Forex backtests
  mt5/            bridge, bars, orders, risk, bots, Trendline Breaker
  strategies/     rule document, engine, validator, signal model
  indicators/     indicator maths
  backtest/       Indian simulator, multi-leg, metrics, sweep
  paper/          India paper trading and its risk checks
  signals/  telegram/  strategy_import/  ai/  alerts/  home/
  orderflow/      gold order flow (uncommitted)
  india_orderflow/ Upstox order flow (uncommitted)
frontend/src/
  api/  lib/      HTTP clients; pure logic
  components/     screens; ui/, shell/, mt5/, fx/, orderflow/, india-orderflow/
mt5/              AlgoBridge.mq5
infra/            compose files
docs/             specs, decision log, board
mockups/  data/   static HTML mockups; local data files
.github/          CI, agents, skills
```

**Responsibilities that are scattered**

| Concern | Lives in |
|---|---|
| Order flow | `market/`, `live/tick_recorder`, `orderflow/`, `india_orderflow/` |
| Forex | `fx/`, `mt5/`, `orderflow/` (gold) |
| Candle rebuilding | `data/aggregate`, `data/live`, `live/store`, `data/chart_timeframes`, `fx/data` |

Size: about 58,500 lines of backend code and 36,600 of frontend code, excluding tests.


## 06. Application startup

1. The container runs `alembic upgrade head`, then the seed (dev only), then **one** server process.
2. `main.py` loads settings, sets up logging, registers routes.
3. Background jobs start only if switched on:

| Job | Switch | Default |
|---|---|---|
| Flattrade feed and live runner | `LIVE_RUNNER_ENABLED` | off |
| Feed and tick recorder only | `LIVE_FEED_ENABLED` | off |
| Contract file download | `FNO_MASTER_REFRESH_ENABLED` | **on** |
| Telegram reader, login reminder | own switches | off |
| Gold and Indian order flow resume | own switches | **on** (connects only if you left it running) |
| MT5 bot restart notes | `MT5_BOTS_ENABLED` | off |

4. The browser applies the theme, restores the session, then shows sign-in or the app.

**Limit:** broker sessions, replays and paper order-flow runs are held in memory. Run one process only; order-flow resume has no lock.

## 10. Dependency and coupling

```mermaid
graph LR
  UI --> API
  API --> STR[strategies]
  API --> BT[backtest]
  API --> PAP[paper]
  API --> MT5[mt5]
  API --> OF[orderflow]
  BT --> STR
  PAP --> STR
  MT5 --> STR
  OF --> STR
  BT --> DATA[data and candles]
  PAP --> DATA
  MT5 --> DATA
  LIVE[live: Flattrade] --> DATA
  LIVE --> PAP
  IOF[india_orderflow] --> OF
```

| Coupling | State |
|---|---|
| Strategy → broker or data provider | **None. Good** |
| Strategy → market | Implicit; refusals scattered |
| Engines → shared rules | Rule evaluation shared; **trade lifecycle written separately** in about 8 places |
| India → gold order flow | Reuses its types and errors |
| Database | Shared `instruments` and `candles`, separated by string checks |
| Frontend | One API client; some business maths repeated (charges, MT5 sizing) |
