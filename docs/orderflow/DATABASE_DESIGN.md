# OrderFlow — database design

Built in phase 6 (migration `0028`, decision D144). The owner confirmed on 2026-12-25 that the exchange's terms were read and that its market data may be stored.

## 1. Where data goes

| Data | Place | Why |
|---|---|---|
| Users, settings, strategies, accounts | PostgreSQL, existing tables | Stay where they are |
| Raw depth changes, trades, snapshots | Parquet files, one per contract, kind and hour | Large, written once, read in order for replay |
| Minutes of trades and of the heatmap, faults, sessions, file index | PostgreSQL | Small, queried by time |
| Which feed runs, and whether it is recorded | Two rows in `system_controls` | Survive a restart |

Files are in `ORDERFLOW_DATA_DIR` (`/data/orderflow` in the container, `data/orderflow` in the repo folder, ignored by git).

**ClickHouse is not used.** As far as we know its server has no native Windows build, and the owner's VPS runs without Docker. It is also one more service to back up. Look at it again if measured volume passes about 5 GB a day, or if a chart query stays above one second.

A rendered picture is never stored.

## 2. Volume

Measured on 25 December 2026, a quiet holiday, over some minutes of `XAUUSDT` and scaled up. A normal weekday is expected to be several times more; OF-204 and the first full recorded day will tell.

| What | A day | Kept in all |
|---|---|---|
| Raw files | About 45 MB (short files; full hours should pack better) | 14 days: about 0.6 GB |
| Heatmap by the second | About 13 MB | 7 days: about 0.1 GB |
| Heatmap by the minute | About 13 MB | 1 year: about 5 GB |
| Minutes of trades | Under 1 MB | 1 year: small |

## 3. Tables

Times inside the data are UTC milliseconds, prices whole ticks and quantities whole lot steps, as in the engines. The tick and step size stand in `of_instruments`.

| Table | Columns | Key and index | Kept |
|---|---|---|---|
| `of_instruments` | id, venue, symbol, instrument_type, base_asset, quote_asset, tick_size, step_size, contract_multiplier, data_source, simulated, first_seen, last_seen | Unique (venue, symbol, tick_size, step_size) | Always |
| `of_recording_sessions` | id, instrument_id, started_at, ended_at, status (`recording`, `ended`, `interrupted`, `failed`), end_reason, format_version, pinned | (instrument_id, started_at) | Always |
| `of_files` | id, session_id, kind, path, first_ms, last_ms, first_id, last_id, rows, bytes, sha256, complete | (session_id, kind, first_ms) | With its file |
| `of_minutes` | instrument_id, start_ms, session_id, open, high, low, close, buy, sell, trades, first_id, last_id, levels | Primary (instrument_id, start_ms, session_id) | 1 year |
| `of_heatmap_minutes` | instrument_id, start_ms, session_id, known_seconds, seconds, summary | Primary (instrument_id, start_ms, session_id) | `seconds` 7 days, the row 1 year |
| `of_quality_events` | session_id, number, kind, detail, state, started_ms, ended_ms, from_id, to_id, repeats | Primary (session_id, number) | Always |

| `of_runs` | id, user_id, strategy_version_id, kind (`paper`, `backtest`), status, message, instrument_id, contract, settings, from_ms, to_ms, done_ms, state, result, ended_at | Index (user_id, created_at) | Until the owner deletes it |
| `of_run_trades` | run_id, seq, side, qty, signal_ms, entry_ms, entry_price, exit_ms, exit_price, exit_reason, stop, target, gross, fees, funding, net, spread_cost, slippage_cost, worst, best, unseen_ms, entry_features, exit_features | Primary (run_id, seq); unique (run_id, signal_ms) | With its run |
| `of_run_notes` | run_id, seq, at_ms, rule, detail | Primary (run_id, seq) | With its run |

- `levels` is what was bought and sold at each price of the minute. `seconds` is up to 60 columns of the heatmap. `summary` is their average and largest quantity per price. All three are packed (`packing.py`). One row per price and second would be tens of millions of rows a day.
- Longer bars and wider price rows are sums of minutes, as in the live engine.
- Two recordings can share a minute, for example around a restart. Each has its own row; the reader adds them, or takes the fuller one if both hold the same trades.
- A changed tick or step size makes a new row in `of_instruments`. The reader uses the newest one and does not mix them.
- Paper runs (phase 12, migration 0029): signals are not a table of their own; a decided entry is a row of `of_run_trades` (its unique `signal_ms` stops a bar being taken twice) and a refused one is a row of `of_run_notes`. `state` holds what a live run needs to go on after a restart. Money columns are Decimal in the contract's quote currency (USDT) and are never added to INR rows. Deleting a run deletes its trades and notes.
- Walls, gaps and indicators have no table: a replay of the raw files gives them again, exactly. The rules for wall alerts are one row of `system_controls`, and the strategy version watched for alerts is another (`orderflow_strategy_alert`). Strategies stay in their own tables; phase 10 needs no migration. Tables for signals come with their phase.

### Parquet columns

One row is one event. `seq` is the order of arrival over all three kinds of a session, so a replay can join them.

| Kind | Columns |
|---|---|
| depth | seq, first_id, final_id, prev_final_id, exchange_ms, received_ms, bid_ticks, bid_steps, ask_ticks, ask_steps (lists) |
| trade | seq, trade_id, first_fill_id, last_fill_id, exchange_ms, received_ms, bought, price_ticks, qty_steps, normal_qty_steps, backfilled |
| snapshot | seq, last_update_id, exchange_ms, received_ms, bid_ticks, bid_steps, ask_ticks, ask_steps (lists) |

Each file's metadata holds venue, symbol, tick size, step size and format version, so a file explains itself. Every snapshot the collector fetches is kept: at the start, after each gap and at each check (every ten minutes).

## 4. Writing

- Events wait in memory and are written every 5 s in a worker thread. A slow disk or database cannot delay the book.
- The running hour is a `.part` file whose finished writes stay readable. When its hour is over it becomes a Parquet file (zstd) under a temporary name, is hashed and renamed.
- A crash loses at most the last seconds. The next start turns the `.part` files into Parquet, marks them incomplete and the recording `interrupted`.
- If more than 200,000 events wait, a write fails or free space is under the limit, the recording ends as `failed` with the reason. The live screens go on. Events are never dropped quietly.
- A database that does not answer only delays the minutes; they wait in memory (up to 2,000) while the files go on.
- A minute is stored 3 s after its end, and again if a late trade changes it. Writing it twice gives the same row.

## 5. Retention

An hourly job deletes what is past its time. A pinned recording is left alone. 0 days keeps everything.

| Setting | Default | What |
|---|---|---|
| `ORDERFLOW_RAW_KEEP_DAYS` | 14 | Files |
| `ORDERFLOW_HEATMAP_KEEP_DAYS` | 7 | Heatmap by the second |
| `ORDERFLOW_TOTALS_KEEP_DAYS` | 365 | Minutes of trades and of the heatmap |
| `ORDERFLOW_DISK_WARN_GB` | 10 | Data health warns below this |
| `ORDERFLOW_DISK_STOP_GB` | 5 | No recording below this |

## 6. Gaps

- **Trades.** The venue numbers them. A stored bar is `complete` only if the numbers run through it and join the minutes on both sides. A quiet bar is given only if the numbers prove that nothing traded.
- **Lost trades** are fetched from the exchange's history and marked `backfilled`, also those between two recordings if the last one ended less than a day ago and at most 50,000 are missing. They do not enter the list of latest trades or the measure of large trades.
- **Lost order book** cannot be fetched later. Seconds without a proven book have no column, and `known_seconds` says how many of a minute were known.
- The time between two recordings is a fault of the kind `not_recorded` with the reason the first one ended.

## 7. Migration

One Alembic migration per phase, starting at `0028`. Every one has a downgrade and is tried on a copy first. No existing table changes.
