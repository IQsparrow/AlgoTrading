# Indian OrderFlow — architecture

Status: **approved by the owner on 2026-12-25 ("Start Phase 1").** Built so far: provider contract, Upstox provider, contract finder, book, collector and feed check, as new files that nothing in the app uses yet. Written 2026-12-25 from the audit (`00-repository-audit.md`) and the Upstox check (`02-upstox-integration.md`).

The module starts on a free feed and is designed for paid ones too: `03-market-data-contract.md` lists every feed shape it accepts and how that is proven before paying.

## 1. Shape

```text
Upstox feed (owner's token)     Recorded files          later: Upstox Plus, Dhan, Flattrade
          \                          |                           /
           +------------ Provider contract and capabilities ----+
                                     |
                        Normaliser (ticks, steps, UTC ms, quality label)
                                     |
                 Collector: one connection, many instruments, health
                    |-- Book (as deep as the feed) and its figures
                    |-- Volume by price (estimate)        |-- Recorder (files, minutes)
                    |-- Engines reused from app/orderflow: heatmap, ladder, walls, gaps, VWAP
                                     |
                    REST and WebSocket (owner only)  ->  India > OrderFlow screens
```

It runs inside the existing backend process, as the gold feed does. It is a second module beside `app/orderflow`, not a change of it.

## 2. Rules

1. **India is its own market.** An Indian book is never joined with gold, Forex, crypto or MT5 data, and has its own screens under India.
2. **The feed decides what is shown.** Each provider states what it can do; a screen for something the provider cannot prove is off or marked as an estimate.
3. **Nothing is made up.** A level, trade or bar that did not arrive is unknown, never zero and never filled in.
4. **Every figure has a quality label** (section 5), and the label travels to the screen, the recording, the rule engine and the AI.
5. Prices are whole ticks and quantities whole units inside; money stays `Decimal`; times are UTC milliseconds inside and IST on screen.
6. **The same code runs live and in replay**, on the event's own clock.
7. **No order code.** The module gives observations and research signals. Paper trades go through the existing risk check.
8. **Owner only**, because of the data terms (`17-security-and-data-rights.md`).
9. **Free today, paid later, no rewrite.** No engine or screen knows a provider's name or a fixed number of levels. They read the provider's capabilities.
10. Modest words: "large visible quantity", "no longer visible". Never "spoofing", "iceberg", "institution".

## 3. Provider contract

One protocol in `providers/base.py`:

`connect`, `disconnect`, `subscribe(instruments)`, `unsubscribe(instruments)`, `status`, `capabilities`, `events()`, `history_candles(...)`, and optionally `history_depth(...)` and `history_trades(...)`. A provider may run more than one connection (prices on one, deep books on another).

Signing in is not part of it: a provider is built with credentials that the Connections store already holds.

Capabilities, as the Upstox Standard provider will declare them (from the documentation; fields marked * are confirmed in phase 1 and 7):

| Capability | Value |
|---|---|
| provider | `UPSTOX_STANDARD` |
| live data | yes |
| depth levels a side | 5 * |
| every trade | not yet tested |
| side of a trade | no (no such field) |
| orders at a level | no |
| sequence numbers | no |
| open interest | yes, in the full feed * |
| past candles | yes, with open interest |
| past depth | no |
| replay | from own recordings |
| may be shown to others | no |

A provider with 30 or 200 levels, or with real trades, only changes this table. Engines and screens read it: more levels draw more rows, and "verified footprint" turns on by itself when a provider declares trades with a side. The full list of capabilities, with a proof state for each, is in `03-market-data-contract.md` section 3.

## 4. Events

| Event | Fields |
|---|---|
| Tick | provider, instrument, exchange time (`ltt`, `currentTs`), arrival time, last price, last quantity, day volume, open interest, average price, total buy and sell quantity, quality |
| Book picture | instrument, times, up to N bid and ask levels (price, quantity, order count or none), quality |
| Book change | For providers that send a first picture and then changes, with sequence numbers. Not used by Upstox |
| Feed status | connected, market state per segment (from `market_info`), last message time, reconnect count |
| Trade | Only from a provider that sends real trades. **Upstox Standard sends none**; nothing is turned into a "trade" event for it |

A contract has one id of our own (exchange, underlying, expiry, strike, type); each provider's key is mapped to it, so history survives a change of provider.

## 5. Quality labels

| Label | When |
|---|---|
| `PROVIDER_AGGREGATED` | Normal state for Upstox: the broker's picture of the book, not the exchange's own order stream |
| `VERIFIED` | Reserved for providers with sequence numbers and exchange trades. Upstox Standard never gets it |
| `ESTIMATED` | Figures we derive: volume by price, estimated side |
| `PARTIAL` | Fewer levels than the provider normally sends, or one side missing |
| `STALE` | No message for 5 s in market hours |
| `GAP_DETECTED` | A reconnect or a silence inside a session; figures across it are marked |
| `UNKNOWN` | Before the first message, market closed, or the token ended |

Rules and paper trades may act only on `PROVIDER_AGGREGATED` or `VERIFIED`.

## 6. The book

The book holds as many levels as the provider sends: 5 today, 30 or 200 with a paid feed. Two modes: `PICTURE` (each update replaces the book; Upstox) and `CHANGES` (a first picture, then changes checked by sequence number; the gold book's rules).

- On Upstox each update is taken as the full picture of the best five occupied prices on each side (confirmed in phase 1; if updates turn out partial, the book keeps the last value per level and the page is corrected).
- **Known range:** from the deepest bid sent to the deepest ask sent (the fifth, on the free feed). Inside it, a price without a level is truly empty. Outside it, nothing is known.
- A crossed book, a zero or negative quantity, or a price off the tick grid marks the picture invalid; the last good one is not shown as current.
- Figures: best bid and ask, spread, mid, visible bid and ask quantity, their ratio, imbalance `(bids - asks) / (bids + asks)` (none when the sum is zero or the book is invalid), weighted mid, microprice (only with both best quantities above zero). `tbq` and `tsq` are shown beside them as the broker's totals for the whole book.
- No lock is needed: one event loop owns the books, as in the gold module.

## 7. Engines

| Engine | Source | Note |
|---|---|---|
| Ladder (DOM) | Reuse `orderflow/dom.py` rules and the canvas ladder | Rows outside the known range show "not in the feed" |
| Heatmap | Reuse `orderflow/heatmap.py`: one column a second, only the known range | Built (`05-heatmap-engine.md`). Labelled with the feed's own depth: "the best 5 prices a side" |
| Walls | With few levels (under 20): size against the level's own recent history and a minimum quantity, with a minimum time. With many levels: also the percentile of nearby levels, as for gold. The rule in use is chosen from the depth and shown | States: detected, active, increased, decreased, no longer visible, stale, unknown. No reason is given for a fall |
| Volume profile, VWAP | Growth of the day's volume at the last price, in minutes; reuse `orderflow/profile.py` maths | Always labelled estimated; checked each day against the day's candle volume |
| Gaps, session levels, opening range | From candles; reuse `orderflow/structure.py` | Independent of depth |
| Footprint, delta, CVD | **Off** until phase 7 decides. They read only `Trade` events, so a provider with real trades turns them on | Estimate at best on Upstox |
| Recording, replay | Reuse `files.py`, `packing.py`, `recorder.py`, `replay.py` | A provider "replay" reads the files |

## 8. Storage

- **Raw events:** hourly Parquet files under `INDIAN_ORDERFLOW_DATA_DIR`, one set per instrument and day, written in batches. No row per level in PostgreSQL: a rough count is 20 instruments, a few updates a second, ten levels, 22,500 seconds, which is millions of rows a day. The real rate is measured in phase 1 before anything is decided.
- **PostgreSQL:** sessions (date, completeness), minutes (volume by price, heatmap), feed faults, wall events. The existing `of_*` tables are reused where their shape fits; that is decided in phase 3.
- The request's tables (`market_depth_events`, `market_ticks`, `liquidity_events`, `feed_health`, `market_sessions`) are met by these files and tables; the mapping is written in `14-database-design.md` in phase 3.
- Keep times: raw 7 days, minutes 90 days, both settable. A recording stops and says so when the disk runs low.
- No ClickHouse and no new Redis use unless phase 3's measurement shows PostgreSQL cannot keep up.

## 9. Screens

- India > OrderFlow gets its own tabs, added as phases land: Feed health, DOM, Heatmap, Liquidity, Volume profile, Replay. The gold tabs show under Forex only (done with Feed health).
- The existing India > Markets > Depth and flow (Flattrade) stays as it is. When the Indian ladder exists, that tab gets a link to it; whether Flattrade becomes a second provider here is decided then.
- Same shell, shared parts, tokens, canvas drawing, no blue, 1440 and 390 px, dark and light.
- The browser gets batches (at most 10 messages a second), never one update per packet.
- No trading button anywhere.

## 10. API

REST under `/api/v1/india-orderflow` and one socket at `/api/v1/india-orderflow/ws`, with the gold socket's rules (token in the first message, origin check, no queue on the server). All owner only.

| Phase 1 routes | What |
|---|---|
| `GET /providers` | Each source, what it can do, and what is still missing to start it |
| `GET /feed-health` | State, last message, rates, delay, reconnects, faults, and each resolved contract |
| `POST /feed/start` (`source`: `upstox`, `simulated` or `simulated_deep`), `POST /feed/stop` | The owner's switch, remembered across restarts |

Order book, heatmap, liquidity, volume profile, sessions, recordings, replay and settings routes follow with their phases (`13-api-contract.md`). Whether the gold and Indian APIs become one is decided after gold is finished.

## 11. Settings

In `.env`, with the app's one `Settings` class (no profile files):

`INDIAN_ORDERFLOW_ENABLED` (true), `INDIAN_ORDERFLOW_DATA_DIR`, `INDIAN_ORDERFLOW_RAW_KEEP_DAYS` (7), `INDIAN_ORDERFLOW_MINUTES_KEEP_DAYS` (90), `INDIAN_ORDERFLOW_MAX_INSTRUMENTS` (20), `INDIAN_ORDERFLOW_STALE_SECONDS` (5).

Each name is added when the code that reads it is built; `ENABLED`, `MAX_INSTRUMENTS` and `STALE_SECONDS` exist today. The provider is chosen on the screen, and the plan (standard or plus) in the connection. The watch list is fixed for now: NIFTY (index, future, the call and put at the money) and BANKNIFTY (index, future). Each owner sets it on the tab `Watch list` (IOF-034): any F&O name, its futures, how many strikes around the money and how many expiries. Until then the list is NIFTY and BANKNIFTY. It is stored in `india_orderflow_watch`, without any contract.

## 12. Performance plan

- Decode and normalise on the event loop; a batch of decoded messages is handled together.
- Bounded buffers for the recorder; when one is full the recording ends with a stated reason. Nothing is dropped quietly.
- Measured in phase 1: messages a second, bytes a second, processor and memory, decode time. On the Mac (8 cores, 16 GB, 22 GB of disk free) and, by the owner, on the VPS.
- The limit that moves the collector to its own process is the one in the gold architecture: above 30% of a core, or API answers above 200 ms.

## 13. Phases

The request's phases, unchanged: 0 audit, 1 Upstox connection, 2 book and DOM, 3 recording, 4 heatmap, 5 liquidity and alerts, 6 volume profile and price figures, 7 feed validation, 8 replay, 9 strategy and paper trading, 10 AI, 11 hardening and deployment. Tasks are in `BACKLOG.md`.

Two changes of order are proposed:

1. **Phase 7's measurement starts in phase 1.** The first recorded half hour already answers most of its questions, and the answer decides what is worth building.
2. **Recording (3) before the DOM screen is polished**, so that every later phase can be developed on recorded sessions when the market is closed.
