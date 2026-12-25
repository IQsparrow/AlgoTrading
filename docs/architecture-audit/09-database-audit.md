## 13. Database

| Owner | Tables |
|---|---|
| Identity | users, system_controls, login_reminder_sends |
| Market data | instruments, candles, ingestion_jobs, lot sizes, contract snapshots, underlyings, fx_pairs, market_snapshots, holidays, rate_sets, ticks, live quotes |
| Strategy | strategies, strategy_versions, backtest runs/metrics/trades/sweeps |
| India paper | accounts, risk_profiles, deployments, orders, order_events, executions, positions, cash_ledger, risk_events, external_signals |
| MT5 | connections, symbols, watch, deals, history_requests, orders, deployments, decisions, approvals, bot_events |
| Links | broker, AI and Telegram connections, AI calls, Telegram chats and messages |
| Order flow | instruments, sessions, files, minutes, heatmap, quality, runs, trades, notes |

```mermaid
erDiagram
  users ||--o{ accounts : owns
  users ||--o{ strategies : owns
  users ||--o{ mt5_connections : pairs
  strategies ||--o{ strategy_versions : has
  strategy_versions ||--o{ backtest_runs : tested
  strategy_versions ||--o{ paper_deployments : runs
  accounts ||--o{ paper_deployments : holds
  paper_deployments ||--o{ orders : creates
  orders ||--o{ executions : fills
  instruments ||--o{ candles : has
  mt5_connections ||--o{ mt5_orders : queues
```

**Good:** `NUMERIC` money, timezone-aware times, append-only ledgers, idempotency keys, one bot decision per bar, immutable versions, encrypted secrets, a single migration chain.

**Problems**
- No `candles.source`.
- No unique key on instruments.
- Several missing foreign keys and indexes.
- Read routes **write** synthetic data.
- No retention for quotes, decisions, candles, AI calls or backtests.
