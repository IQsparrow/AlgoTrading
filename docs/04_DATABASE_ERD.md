# 04 — Database Design (ERD)

> **Money rule:** all monetary/price columns use `NUMERIC(20,6)` (Decimal). Never float.
> **Time rule:** store `TIMESTAMPTZ` in UTC; keep exchange/source timestamp + session context where relevant.
> **IDs:** UUID primary keys unless noted.

## 1. Domains → Tables

### Identity & Accounts
```
users(id, email, password_hash, created_at, settings_json)
accounts(id, user_id→users, name, market['IN'], mode['paper'],
         base_currency['INR'], capital_allocation NUMERIC, enabled bool,
         risk_profile_id→risk_profiles, created_at)
risk_profiles(id, account_id→accounts, max_order_qty, max_notional NUMERIC,
              max_open_positions, max_trade_loss NUMERIC, max_daily_loss NUMERIC,
              allowed_instrument_filter_json, kill_switch bool, version, created_at)
```

### Instruments (F&O-capable schema)
```
instruments(id, symbol, exchange['NSE'/'BSE'], segment['EQ'/'IDX'/'FUT'/'OPT'],
            name, isin, lot_size, tick_size NUMERIC, instrument_token,
            -- F&O fields (nullable until Phase 1b):
            underlying_symbol, expiry_date, strike NUMERIC, option_type['CE'/'PE'],
            active bool, created_at)
exchange_calendar(id, exchange, trading_date, is_holiday,
                  session_open_utc, session_close_utc)
```

### Market Data
```
data_sources(id, name, kind['csv'/'free'/'paid'], config_json, enabled)
ingestion_jobs(id, source_id→data_sources, instrument_id→instruments,
               timeframe, from_ts, to_ts, status, rows_ingested,
               quality_report_json, created_at)
candles(id, instrument_id→instruments, timeframe['1m'...'1d'],
        ts_utc TIMESTAMPTZ, open NUMERIC, high NUMERIC, low NUMERIC,
        close NUMERIC, volume NUMERIC, open_interest NUMERIC NULL,
        UNIQUE(instrument_id, timeframe, ts_utc))
        -- high-volume: partition by (timeframe, month) when justified;
        -- bulk bars also stored as Parquet, candles table for recent/queries.
```

### Strategies (versioned, immutable)
```
strategies(id, user_id→users, name, description, created_at)
strategy_versions(id, strategy_id→strategies, version_int,
                  dsl_json JSONB, dsl_schema_version, validated bool,
                  created_at, UNIQUE(strategy_id, version_int))  -- IMMUTABLE
strategy_templates(id, name, dsl_json, category)
strategy_deployments(id, account_id→accounts, strategy_version_id→strategy_versions,
                     mode['backtest'/'paper'], enabled bool, settings_json,
                     risk_overrides_json, created_at)
```

### Backtesting
```
backtest_runs(id, strategy_version_id→strategy_versions, account_id→accounts NULL,
              data_snapshot_json, from_ts, to_ts, cost_model_json,
              status, created_at, finished_at)
backtest_trades(id, run_id→backtest_runs, instrument_id→instruments,
                side['BUY'/'SELL'], qty, entry_ts, entry_price NUMERIC,
                exit_ts, exit_price NUMERIC, pnl NUMERIC, costs NUMERIC,
                mae NUMERIC, mfe NUMERIC)
backtest_metrics(id, run_id→backtest_runs, net_return NUMERIC, max_drawdown NUMERIC,
                 win_rate NUMERIC, profit_factor NUMERIC, expectancy NUMERIC,
                 avg_win NUMERIC, avg_loss NUMERIC, exposure NUMERIC,
                 turnover NUMERIC, sharpe_like NUMERIC, metrics_json)
```

### Orders / Fills / Positions / Ledger (paper now, live later)
```
orders(id, account_id→accounts, deployment_id→strategy_deployments NULL,
       instrument_id→instruments, client_idempotency_key UNIQUE,
       side, order_type['MARKET'/'LIMIT'/'SL'/'SL-M'], qty, price NUMERIC NULL,
       product['CNC'/'MIS'/'NRML'], validity['DAY'/'IOC'],
       status['NEW'/'PARTIAL'/'FILLED'/'REJECTED'/'CANCELLED'/'UNKNOWN'],
       mode['paper'/'live'], created_at, broker_order_id NULL)
order_events(id, order_id→orders, event_type, payload_json, ts_utc)  -- append-only
executions(id, order_id→orders, fill_qty, fill_price NUMERIC, fee NUMERIC, ts_utc)
positions(id, account_id→accounts, instrument_id→instruments, net_qty,
          avg_price NUMERIC, realized_pnl NUMERIC, unrealized_pnl NUMERIC,
          updated_at, UNIQUE(account_id, instrument_id))
cash_ledger(id, account_id→accounts, entry_type['TRADE'/'FEE'/'TAX'/'ADJUST'],
            amount NUMERIC, balance_after NUMERIC, ref_order_id NULL, ts_utc)
            -- append-only, double-entry style
trades(id, account_id→accounts, instrument_id→instruments,
       open_ts, close_ts NULL, net_pnl NUMERIC, status['OPEN'/'CLOSED'])
```

### Risk / Journal / Audit
```
risk_events(id, account_id→accounts, order_id→orders NULL, rule, decision['REJECT'/'WARN'],
            reason, snapshot_json, ts_utc)   -- append-only
trade_journal(id, account_id→accounts, trade_id→trades NULL, note, tags, created_at)
notifications(id, account_id→accounts NULL, level, title, body, read bool, ts_utc)
audit_log(id, user_id→users, action, entity, entity_id, before_json, after_json, ts_utc)
system_events(id, component, level, message, meta_json, ts_utc)
```

## 2. Key Relationships

- `users 1─N accounts 1─N (deployments, orders, positions, ledger, risk_events)`
- `strategies 1─N strategy_versions` (versions immutable; deployments reference a version)
- `orders 1─N order_events` and `orders 1─N executions`
- `backtest_runs 1─N backtest_trades` and `1─1 backtest_metrics`

## 3. Integrity Rules

- `orders.client_idempotency_key` UNIQUE → duplicate-order prevention.
- `candles` UNIQUE(instrument, timeframe, ts) → no duplicate bars.
- `strategy_versions` immutable (no UPDATE/DELETE; new change = new version).
- `cash_ledger`, `order_events`, `risk_events`, `audit_log` are **append-only**.
- All money NUMERIC; reconciliation rebuilds positions from executions + ledger.
