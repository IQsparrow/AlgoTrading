# 05 — API & WebSocket Design

Base URL: `/api/v1`. Auth: Bearer JWT (single user). All money as strings (Decimal-safe). Timestamps ISO-8601 UTC.

## REST Endpoints

### Auth
```
POST /auth/login            {email, password} → {access_token}
GET  /auth/me               → {user}
```

### Accounts & Risk
```
GET    /accounts                         → [account]
POST   /accounts                         {name, capital_allocation, risk_profile} → account
GET    /accounts/{id}                    → account
PATCH  /accounts/{id}                    {enabled, capital_allocation, ...} → account
GET    /accounts/{id}/risk               → risk_profile
PUT    /accounts/{id}/risk               {limits...} → risk_profile (new version)
POST   /accounts/{id}/kill-switch        {enabled: bool} → {status}
```

### Instruments & Market Data
```
GET  /instruments?segment=EQ&exchange=NSE&q=INFY     → [instrument]
GET  /instruments/{id}                               → instrument
POST /data/ingest   {source, instrument_id, timeframe, from, to} → ingestion_job
GET  /data/ingest/{job_id}                           → ingestion_job (status/quality)
GET  /candles?instrument_id=..&timeframe=15m&from=..&to=..  → [[ts,o,h,l,c,v,oi?,flags[]]]  (money as strings; ts UTC ISO)
GET  /live/candles?instrument_id=..&timeframe=1m&limit=300  → {timeframe, data_sources[], market_open, as_of, rows[]}
```
- `POST /data/ingest` `source` ∈ {`csv`, `synthetic`}. `synthetic` is deterministic and labelled SYNTHETIC in `data_sources`.
- `GET /candles` with `from` returns the earliest bars at or after `from` (ascending). Without `from`, it returns the latest bars up to `to` (or now), ascending. `to` is inclusive.
- `GET /live/candles` advances purely synthetic series to now (CSV-only series are never extended with synthetic bars) and returns the latest bars.

### Indicators (M3)
```
GET /indicators?instrument_id=..&timeframe=..&name=EMA|SMA|RSI|MACD|ATR|VWAP
    [&period=..] [&fast=..&slow=..&signal=..]   (MACD only)
    [&to=<UTC ISO>] [&limit=2000 (max 10000)]
    → {name, timeframe, params, series: {key: [[ts, value|null], ...]}}
```
- Computed server-side from the candles table. Bars are loaded with `ts_utc <= to`, ascending, so `to` is the no-look-ahead cutoff.
- Warm-up values are `null`. Values are money strings (Decimal, never float).
- Defaults: EMA 20, SMA 50, RSI 14, ATR 14, MACD 12/26/9, VWAP (session-reset, typical price). `period` is limited to 1–500.
- Errors: 404 unknown instrument; 422 invalid params. Auth required.

### Strategies
```
GET    /strategies                       → [strategy]
POST   /strategies                       {name, description} → strategy
POST   /strategies/{id}/versions         {dsl_json} → strategy_version (validates; immutable)
GET    /strategies/{id}/versions         → [version]
GET    /strategies/{id}/versions/{v}     → version
POST   /strategies/validate              {dsl_json} → {valid, errors[]}
GET    /strategy-templates               → [template]
```

### Backtesting
```
POST /backtests        {strategy_version_id, from, to, cost_model, data_snapshot} → run (queued)
GET  /backtests/{id}                         → run (status)
GET  /backtests/{id}/trades                  → [trade]
GET  /backtests/{id}/metrics                 → metrics
GET  /backtests/{id}/report                  → {equity_curve, trades, metrics}
```

### Paper Trading
```
POST /deployments        {account_id, strategy_version_id, mode:'paper', settings} → deployment
PATCH /deployments/{id}  {enabled} → deployment
GET  /accounts/{id}/orders       → [order]
GET  /accounts/{id}/positions    → [position]
GET  /accounts/{id}/ledger       → [ledger_entry]
GET  /accounts/{id}/trades       → [trade]
POST /orders             {account_id, instrument_id, side, order_type, qty, price?,
                          client_idempotency_key} → order   (manual paper order; risk-checked)
POST /orders/{id}/cancel → order
```

### Journal / Analytics / Audit
```
GET  /accounts/{id}/journal     → [entry]
POST /accounts/{id}/journal     {trade_id?, note, tags} → entry
GET  /accounts/{id}/analytics   → {summary metrics}
GET  /accounts/{id}/risk-events → [risk_event]
GET  /audit                     → [audit_log]
GET  /notifications             → [notification]

News events (N-10; read: signed in, write: owner; values are decimal strings)
GET  /news/events?from&to&importance&category&status&country&currency&as_of&limit&offset → {items,total}
GET  /news/events/{id}?as_of   → event + history (every version, newest first)
POST /news/events              {client_ref, title, category, scheduled_at|occurred_at, …}
POST /news/events/{id}/versions {…}   a correction: adds a version, never edits one
POST /news/import?dry_run      file .csv|.json (1 MB, 2000 rows): all rows or none
```

## Error Format
```json
{ "error": { "code": "RISK_REJECTED", "message": "max_daily_loss exceeded",
             "details": { "rule": "max_daily_loss", "limit": "5000", "current": "5200" } } }
```

## WebSocket

`GET /ws` (authenticated). Client subscribes to topics; server pushes JSON frames.

```
// subscribe
{ "op": "subscribe", "topics": ["candles:INSTID:15m", "account:ACCTID:orders",
                                 "account:ACCTID:positions", "account:ACCTID:pnl",
                                 "system:status"] }

// server frames
{ "topic": "candles:INSTID:15m", "data": [ts,o,h,l,c,v] }
{ "topic": "account:ACCTID:orders", "data": { order... } }
{ "topic": "account:ACCTID:positions", "data": { position... } }
{ "topic": "account:ACCTID:pnl", "data": { realized, unrealized, equity } }
{ "topic": "system:status", "data": { data_quality, connections, kill_switch } }
```

## Conventions

- Idempotency: order creation requires `client_idempotency_key` (UNIQUE in DB).
- Pagination: `?limit=&cursor=` for list endpoints.
- Versioning: strategy POST always creates a new immutable version.
- Mode safety: every order/deployment carries explicit `mode`; API refuses to mix paper/live.
