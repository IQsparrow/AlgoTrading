# OrderFlow — API design

All routes are under `/api/v1/orderflow` and need a signed-in user. Changing something needs the owner. Errors use the platform's form: `{"error": {"code", "message", "details"}}`. Prices and quantities are text; times are UTC with milliseconds.

## 1. Built now

| Route | Who | Does |
|---|---|---|
| `GET /feed?depth=1..50` | Signed in | State, book, delta, CVD and health of the one running feed |
| `POST /feed/start` `{"source": "binance" or "mock", "symbol": "XAUUSDT"}` | Owner | Starts it and remembers it. `symbol` may be left out. The same choice again changes nothing; another one replaces it. A symbol the source does not offer is refused with 422 |
| `POST /feed/stop` | Owner | Stops it, also for the next restart |
| `GET /instruments` | Signed in | Every source with its gold perpetuals: tick, step, multiplier, `running`. A source that cannot be read has its reason in `error` |
| `GET /instruments/{id}/book?depth=1..200` | Signed in | The live book of the running instrument, with `mode`, `status`, `usable` and `gaps` (the latest faults). 404 when no feed runs for it |
| `GET /instruments/{id}/delta?interval=&cvd=session\|rolling\|start&window_minutes=&limit=1..500` | Signed in | Bars of `1s` to `1h` with buy, sell, delta, prices and CVD in one reading. `complete` and `cvd_complete` say whether trades are missing. The rolling window runs from one bar to 60 minutes for bars under a minute, else to 1,440 |
| `GET /instruments/{id}/trades?limit=1..500&before=&min_qty=&large=` | Signed in | Newest trades first, from the last 5,000 in memory (500 large ones). `next_before` opens the next page. `from` and `to` come with recording in phase 6 |

Answer of the three feed routes:

```json
{
  "enabled": true, "running": true, "source": "binance",
  "sources": [{"id": "binance", "label": "…", "simulated": false}],
  "status": "VALID", "usable": true, "reason": "",
  "instrument": {"instrument_id": "binance_usdm:XAUUSDT", "venue": "binance_usdm", "symbol": "XAUUSDT",
    "instrument_type": "PERPETUAL", "base_asset": "XAU", "quote_asset": "USDT", "tick_size": "0.01",
    "step_size": "0.001", "contract_multiplier": "1", "data_source": "binance_usdm", "simulated": false},
  "available": ["XAUUSDT", "XAUTUSDT", "PAXGUSDT"],
  "book": {"best_bid": "3643.49", "best_ask": "3643.50", "spread": "0.01", "mid": "3643.495",
    "bids": [{"price": "3643.49", "qty": "80.180", "cumulative": "80.180"}], "asks": [],
    "levels_held": {"bids": 1048, "asks": 1051}, "known_from": "3629.29", "known_to": "3658.12"},
  "quality": [{"number": 1, "kind": "gap", "detail": "…", "state": "repaired", "started_at": "…", "ended_at": "…",
    "seconds": 2.4, "from_id": 102, "to_id": 106, "repeats": 0}],
  "flow": {"since": "…", "buy": "29.667", "sell": "0.505", "cvd": "29.162", "delta_percent": "96.7",
    "trades": 28, "complete": true, "missing_trades": 0, "interruptions": 0, "duplicates": 0,
    "bars": [], "recent": []},
  "health": {"last_event_age_ms": 1, "latency_ms_p50": 145, "latency_ms_p95": 300, "sequence_gaps": 0,
    "snapshots": 1, "reconnects": 0, "invalid_messages": 0, "book_checks": 4, "book_mismatches": 0, "recording": false}
}
```

`book` is `null` whenever the book is not proven. Prices outside `known_from` and `known_to` are unknown, not empty.

Fault kinds: `gap`, `crossed`, `out_of_range`, `buffer`, `invalid`, `disconnect`, `rate_limited`, `failed`, `stale`, `mismatch`, `check_failed`, `trades_missing`.

`GET /feed` serves the Overview tab. The live heatmap comes over the WebSocket (section 3).

### Recordings (phase 6)

| Route | Who | Answer |
|---|---|---|
| `GET /recordings?limit=1..200` | Signed in | The switch, the current recording and the newest ones |
| `POST /recordings` | Owner | Switch on: the running feed and every later one is recorded. Refused under the disk limit |
| `POST /recordings/stop` | Owner | Switch off |
| `PUT /recordings/{id}/pin` `{"pinned": true}` | Owner | The clean-up leaves it alone |
| `GET /recordings/{id}/faults?limit=1..500` | Signed in | What went wrong while it ran, newest first |
| `GET /health` | Signed in | Feed, recorder, disk and its limits, stored sizes, days kept |
| `GET /instruments/{id}/history/footprint?from=&to=&interval=1m..1h&row=&ratio=&min_qty=` | Signed in | Stored bars with rows, POC and imbalances; `complete` as in `DATABASE_DESIGN.md` section 6; at most 2,000 rows |
| `GET /instruments/{id}/history/heatmap?from=&to=&seconds=1|60&value=average|largest&row=` | Signed in | At most 600 columns in the form of the live channel; by the minute with `known_seconds` |
| `GET /instruments/{id}/history/trades?from=&to=&after=&min_qty=&limit=1..2000` | Signed in | From finished files, so without the running hour; `backfilled` marks fetched ones |

`from` and `to` need a time zone and may be one day apart. `next_from` or `next_after` opens the rest. The answers carry `source`, `simulated` and `mode: HISTORICAL`.

### Replays (phase 7)

Any signed-in user. One replay a person, three on the server; it closes after 15 minutes without a reader. Someone else's replay is a 404. A replay reads files only and never touches the live feed.

| Route | What |
|---|---|
| `GET /replays/days` | Days (IST) with finished recordings, and which parts of them were recorded |
| `POST /replays` `{instrument_id, from, to, at?}` | Opens a stretch of up to 24 hours, paused at `at` |
| `GET /replays/{id}` | Moment, status, speed, `loading`, `ended`, the last space that was `skipped` |
| `PATCH /replays/{id}` `{playing?, speed?, at?}` | Play or pause; speed 1, 2, 5, 10, 30 or 60; another moment. Answers when that moment is loaded |
| `DELETE /replays/{id}` | Closes it |
| `GET /replays/{id}/delta`, `/trades`, `/volume-profile`, `/indicators`, `/walls`, `/structure` | As the live routes, with `mode: REPLAY` |

### Volume profile and VWAP (phase 8)

| Route | What |
|---|---|
| `GET /instruments/{id}/volume-profile?from=&to=&row=` | Volume at each price, `poc`, `val`, `vah`, `vwap`. Without a range: today from 00:00 UTC. Up to 24 hours, cut to whole minutes, at most 2,000 rows. While the feed is stopped a range of stored minutes can be read (`mode: HISTORICAL`) |
| `GET /instruments/{id}/indicators?interval=&limit=&row=&anchor=` | Bars of 1 minute to 1 hour, up to a day, each with the day's `vwap` and `poc` as known at its end, and `anchored`, the VWAP since `anchor` (at most 48 hours back) |

- The running feed's minutes are joined with the stored ones before them, so a restart does not cut the day.
- `poc` and `val` are the lowest price of their row, `vah` is the highest price of its row.
- `complete`, `session_complete` and `anchored_complete` are true only when the exchange's trade numbers prove that no trade is missing.

### Walls, gaps and structure (phase 9)

| Route | What |
|---|---|
| `GET /instruments/{id}/walls?state=&min_score=` | `state`: `active`, `ended` or `all`. Walls since the feed began (the last 300 that ended), the last 200 events, and for each side the threshold and the largest price's share |
| `GET /instruments/{id}/structure?interval=&limit=&swing=&min_gap=` | Fair value gaps of `min_gap` ticks or more, swings with `swing` bars on each side, BOS and CHoCH, divergence and absorption candidates. Up to 500 bars, not more than a day |
| `GET /alerts` | The rules, the message channels and the latest alerts |
| `PUT /alerts` | Owner. `on`, `kinds` (`created`, `withdrawn`, `reduced`, `replenished`, `migrated`), `min_score`, `max_ticks` |

- Every event and figure has `known`: when it could be known. Rules and tests use that time.
- A wall has `traded`, `withdrawn`, `unexplained`, `added` and `replenished`. Its quantity is the start plus the last two minus the first three.
- `since_known: false`: the wall stood there already when the book was first seen.
- An alert goes through the app's alert service, at most one of each kind and instrument in its throttle window. A replay never alerts.
- The screens read these routes every 1 to 2 seconds; there is no socket channel for them.

### Strategies (phase 10)

| Route | Answer |
|---|---|
| `GET /strategy-conditions` | Every figure a rule may use, with its settings, choices and limits. The rule screen is built from it |
| `GET /instruments/{id}/strategy?version_id&bars&at` | A saved version checked on the last `bars` finished bars (1 to 200, 60 without it). `at` picks the bar whose rules are listed |
| `GET /replays/{id}/strategy` | The same for a replay, up to its clock |
| `GET /strategy-alert` | The version watched, the last bar checked and the latest alerts |
| `PUT /strategy-alert` | Owner. `version_id`, or `null` for off |

- `bars`: `time`, `known` (when the bar ended), `close`, `complete`, `in_session`, and `long_entry`, `long_exit`, `short_entry`, `short_exit`; the short ones are `null` without short rules.
- `checks`: `path` (`entry.conditions[1]`), `met`, `value`, `other` (what it was compared with) and `why` when the figure is not known.
- A version without order-flow rules can be checked too.

### AI analyst (phase 11)

| Route | Answer |
|---|---|
| `GET /instruments/{id}/analysis?timeframe&version_id` | The figures the AI would read now. No AI is called |
| `POST /instruments/{id}/analysis` | `timeframe` (`1m`, `5m`, `15m`, `60m`; `5m` without it), `version_id`, `question` (up to 500 characters). Asks the caller's own AI connection |
| `GET`, `POST /replays/{id}/analysis` | The same for a replay, up to its clock |

- Both answers have `as_of` (end of the last finished bar), `data_source`, `data_quality` and `facts`: `id`, `group`, `label`, `value`, and `why` when the value is not known. Section 5 has the rest.
- Refused with 409 before any AI call: a feed or replay that is not usable now, and a last bar with missing trades (`ORDERFLOW_NOT_READABLE`); no AI connection; the month's token budget used up.
- Nothing is stored except the usual line in the AI call log (use case `orderflow_analysis`, tokens, no text).

## 2. Planned REST

Every answer about data carries `instrument_id`, `source`, `simulated`, `mode` (`LIVE`, `HISTORICAL`, `REPLAY`) and `gaps`. Paper trading and backtests are in section 6.

Limits: at most 2,000 rows or one day a call; a cursor gives the rest. A larger range is refused with the limit in the message.

There is no order route in this module.

## 3. WebSocket

`/api/v1/orderflow/ws`, read only. Built: the channels `heatmap`, `footprint` and `dom`. The other screens read REST.

1. The browser sends `{"type": "auth", "token": "…"}` first, within 5 s. The token never goes in the address, where it would reach logs. The sign-in is checked again every minute.
2. It sends `{"type": "subscribe", "channel": "heatmap", "instrument_id": "…", "params": {"row": 5, "minutes": 15}}`. `row` is in ticks. With `replay_id` the channel shows that replay instead of the live feed.
3. Each message is `{"channel", "type", "seq", "instrument_id", "source", "simulated", "mode", "status", "reason", "best", "data"}`. `type` is `snapshot` or `update`; `mode` is `LIVE` or `REPLAY`. Without a running feed there is no `source` or `simulated`.
4. Channel `heatmap`. `data.columns`: `{"t", "first", "bid", "ask", "cells"}`. `t` is the start of the second in UTC ms, `first` the number of the lowest row (its price in ticks divided by `row`), `cells` the resting quantity of each row in lot steps, as base64 of 32-bit little-endian whole numbers. A second or row that is not proven is left out, never sent as zero.
5. `data.trades`: `[id, ms, price in ticks, steps, 1 bought or -1 sold]`.
6. A snapshot of `heatmap` or `footprint` comes in parts with `first` and `last`; it replaces what was shown.
7. At most ten messages a second. The server keeps no queue: each message holds what is new since the one before, so a slow client gets fewer and larger ones. `{"channel": "alive"}` comes after 3 s of quiet.
8. A browser that sees a jump in `seq`, or 10 s of silence, connects again and gets a new snapshot.
9. The `Origin` must be the app's own. Four sockets a user.

| Close code | Meaning |
|---|---|
| 4400 | The request was not understood |
| 4401 | Not signed in, or the sign-in ended |
| 4408 | A message could not be delivered within 30 s |
| 4429 | Four live screens are open already |

### Channel `footprint`

Parameters: `interval` (`1m`, `3m`, `5m`, `15m`, `30m`, `1h`), `row` in ticks (1, 2, 5, 10, 20, 50, 100), `bars` (1 to 120), `ratio` (2 to 10), `min_qty` (text, in the base asset).

- `data.bars`: `{"t", "open", "high", "low", "close", "buy", "sell", "trades", "poc", "complete", "forming", "rows"}`. An update holds only the bars that changed, each one whole.
- `rows`: `[row number, bought, sold, marks]`, lowest price first. A row without a trade is left out.
- `marks` is a sum: 1 diagonal buy, 2 diagonal sell, 4 same-row buy, 8 same-row sell, 16 stacked buy, 32 stacked sell.

### Channel `dom`

Parameters: `row` in ticks, `half` (5 to 50 rows each side), `minutes` (1, 5, 15, 60, 240) of traded quantity.

- `data.rows`: `[row number, bid, ask, bought, sold]`, highest price first; `null` without a proven book. A `null` bid or ask is unknown, not empty.
- `data.imbalance`: `[levels, "0.33"]` for 5, 10 and 20 levels; `null` where the book is not proven that far.
- `data.traded_since`, `data.traded_complete`: from when trades are counted, and whether the feed covered all of it.
- An empty `data` means that only the state or the best price changed.

LIVE and REPLAY never share a subscription: which one it is, is settled when the browser subscribes. A closed replay answers `STOPPED`. After a jump the channel sends a new snapshot.

## 4. Strategy conditions (phase 10)

Rule document schema 1.7 adds one node beside `compare` and `crossover`:

```json
{"type": "orderflow", "metric": "volume_percentile", "params": {"bars": 60}, "op": ">=", "value": "90"}
{"type": "orderflow", "metric": "stacked_imbalance", "params": {"side": "BUY", "row": 10, "ratio": 3, "min_qty": "0"}}
```

- `op` is `>`, `>=`, `<`, `<=` or `==`. A yes or no figure has neither `op` nor `value`. Settings left out are filled in when the version is saved, so the stored document says everything.
- The bar is the strategy's own timeframe, 1 minute to 60 minutes. A daily timeframe, option contracts and partial exits are refused.
- Figures: delta, delta %, delta trend, CVD of the day, CVD change, volume rank, imbalanced prices, stacked imbalance, order book imbalance, spread; nearest wall by distance, size and age, wall withdrawn, wall refilled; price minus VWAP, POC, value area high and low; price gap, break of structure, divergence and absorption candidates; data is whole. The list is in `app/strategies/orderflow.py`.
- AND, OR and nesting come from the existing groups.
- A condition is **not met** when its data is not usable, and the answer says why.
- Every other engine refuses a document with an order-flow condition (`ORDERFLOW_UNSUPPORTED`): backtest, sweep, paper, live paper, bots and chart signals.
- Modes now: analysis, alert, paper trading and backtest on recorded data (section 6). There is no live mode.
- Not offered: a basis threshold, because there is no verified spot source.

## 5. AI answer (phase 11)

The AI gets a table of about 50 figures of the last 12 bars, the name of the source and the question. It never gets trades, book levels or other raw events. With `version_id` the table also has the strategy's rules, each met or not met with its reading.

| Field | Who writes it |
|---|---|
| `outcome`: `shown`, `refused` (by the provider), `rejected` (by the check) | App |
| `answer.observation`, `uncertainty`, `possible_interpretation`, `research_ideas[]` (up to 3) | AI |
| `answer.supporting_evidence[]`, `conflicting_evidence[]`: `text` and the ids of the figures it rests on (`facts`) | AI |
| `data_source`, `data_quality[]` | App |
| `problems[]`, `attempts`, `usage` | App |

The check, before anyone sees the text:

- Evidence names at least one figure. The figure exists and its value is known.
- Every number and time in a piece of evidence stands in the figures it names; elsewhere, in the table or the question. Rounded, computed and shortened numbers (`5k`) are refused. A number may lose its minus sign, not gain one.
- Refused words: kinds of traders, manipulation, hidden orders, guarantees, what the price will do, and instructions to trade.
- A refused answer goes back once with the reasons. If the second one fails too, only the reasons are shown.

What it cannot check: whether a sentence draws the right conclusion from a right number. The screen says so.

## 6. Paper trading and backtests (phase 12)

Prefix `/api/v1/orderflow/runs`. Any signed-in user, own runs only. Everything is simulated; no route places an order.

| Route | Answer |
|---|---|
| `GET ""` | `runs` (newest first), `defaults` (the settings), `funding_hours`, `max_days` (14) |
| `POST ""` | `kind` (`paper` or `backtest`), `instrument_id`, `version_id`, `settings`; a backtest also `from`, `to`. A paper run follows the live feed from now on; at most 3 are open. One backtest runs at a time, in its own process |
| `GET /{id}` | The run: strategy, contract, settings, status (`running`, `closing`, `ended`, `cancelled`, `failed`), `report`, `trade_list` (newest first), `notes` (refused entries), `result` (backtest: fingerprint, unrecorded seconds, gaps) and `live` (a paper run: feed, last bar checked, cash, open position, problem) |
| `GET /{id}/trades/{seq}` | One trade, and the figures kept at its entry and at the last bar before its exit (`entry_features`, `exit_features`) |
| `POST /{id}/stop` | A paper run takes no new trade and closes its position at the next proven price; a backtest is cancelled |
| `DELETE /{id}` | Deletes the run and its trades |
| `POST /{id}/review` | The AI reads the report and the last 12 trades (section 5's check; use case `orderflow_analysis`). 409 when no trade is finished, no AI connection, or the budget is used |

- **Settings** (all editable, with the defaults): capital 10,000 USDT; fee 0.05 % a side; slippage 1 tick; delay 250 ms; funding 0.01 % every 4 hours; leverage 1; largest size 10 oz; most one trade may lose and daily loss stop (300) optional. The fee is an assumption, not a verified rate of XAUUSDT. Funding is charged to either side, as an assumed cost.
- **Fills.** A decision at the end of a bar reaches the market after the delay, takes what rests on the other side of the book, best price first, then the slippage. A stop is a market order; a target fills at its price. Without a proven book nothing fills: an entry is given up, an exit waits.
- **Risk.** Every entry goes through `app/paper/risk.check_entry`. A refused entry opens nothing and is noted once with its reason. An entry later than 10 s after its bar is refused; so is one that waited more than 10 s for a proven price. A reason names a gap in the data or a thin book when that was the cause.
- **Backtest.** Reads the closed recording files and the stored minutes; the same rules engine, the same desk. Unrecorded time is listed (`result.gaps`); nothing opens in it and an open position waits. Equal inputs give an equal `fingerprint`.
- **Separation.** Money is in the contract's quote currency (USDT) and is never converted or added to the INR accounts. Fills are on the perpetual's book, not on spot XAUUSD, and the screen says so.
- Not supported: partial exits and ATR stops without the indicator in the document (refused when the run starts), several positions at once, live orders.
