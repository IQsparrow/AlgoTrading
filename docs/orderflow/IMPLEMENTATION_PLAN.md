# OrderFlow — implementation plan

One phase at a time. The platform works after every phase, and each ends with its tests, a walk on screen and an updated `TASK_TRACKER.md`. Phases 0 and 1 are done and approved. Phase 2 is built; its long run ends on 29 December.

## 1. Phases

| Phase | Result | Depends on | Done when |
|---|---|---|---|
| 0 Analysis and architecture | These seven documents | – | Owner has reviewed them |
| 1 Discovery and proof of concept | Live gold book, delta and CVD in a development panel | 0 | Rebuilt book equals the exchange's; faults are shown |
| 2 Collector, snapshot, book | Runs for days without help, starts with the app, instruments from the API | 1, review | 24 h run with every gap explained and repaired |
| 3 Trades and core figures | Session and rolling CVD, large trades, chosen intervals | 2 | Known-input tests pass; one hour agrees with the exchange's own candle volume |
| 4 Heatmap MVP | WebSocket and canvas heatmap with trade bubbles | 2, 3 | 30 min at 30 frames a second or better without memory growth |
| 5 Footprint and DOM | Footprint bars, imbalances, ladder | 3, 4 | Row totals equal bar totals for every bar |
| 6 Storage | Recording, files, retention, Data health | 2, 3, **owner's reading of the terms** | One day recorded, restarted once, no unexplained gap |
| 7 Replay | Recorded day through the same engines | 6 | Two replays give the same bytes; replay equals live |
| 8 Profile and VWAP | Fixed, visible, session profile; VWAP; anchored VWAP | 6 | Value area tests; profile total equals volume |
| 9 Walls, FVG, structure | Events, zones, swings, candidates | 6, 8 | No figure uses a bar later than its known time |
| 10 Strategy builder | Order-flow conditions in rule documents | 8, 9 | A 1.7 document round-trips; older engines refuse it |
| 11 AI analyst | Explained observations | 9 | Every number in an answer is in its facts |
| 12 Paper trading and backtests | Signals to paper trades through the risk engine | 7, 10 | Live paper and replay of the same day agree |
| 13 QA and deployment | Load, long run, VPS | All | A week on the VPS inside its limits |

## 2. Order inside a phase

Pure function with a known-input test, then engine, then route, then screen, then a walk, then documents. No screen is built on a figure that has no test.

## 3. Decisions of the review

The owner approved the architecture on 2026-12-25 with the recommendations below.

| # | Question | Recommendation |
|---|---|---|
| 1 | First venue | Binance `XAUUSDT`. Verified, free to read, the exchange states the aggressor |
| 2 | Storage | PostgreSQL for totals and Parquet for raw events. Not ClickHouse now |
| 3 | May the data be recorded for the long term? | Yes. The owner confirmed on 2026-12-25 that the exchange's terms were read and storing is allowed. Recording is off until the owner switches it on |
| 4 | Where the collector runs | Inside the backend, one worker, until section 9 of `ARCHITECTURE.md` says otherwise |
| 5 | Paper trading currency | USDT account kept apart from the INR one; no conversion in results |
| 6 | Menu | One OrderFlow item for both markets, as now |

## 4. Risks

| Risk | Effect | Answer |
|---|---|---|
| Exchange blocks or limits the VPS | No live data | Check from the VPS first (OF-103); the adapter allows another venue |
| Terms forbid storage | No replay from recordings | Settled by the owner's answer of 2026-12-25; mock data can be recorded as well |
| Volume on a busy day is many times today's | Disk and CPU | Measure on a normal weekday in OF-204; limits in `DATABASE_DESIGN.md` |
| Perpetual is taken for spot gold | Wrong conclusions | Name and note on every screen; basis only with a verified spot source |
| Snapshot covers a narrow band | Missing levels when the price moves; empty-looking heatmap | Renewed before the price reaches the edge (`ARCHITECTURE.md` 5.1); unknown is drawn as unknown |
| Python event loop stalls | Late book | Delay shown on screen; split the process at the stated limits |

## 5. Dependencies

None added. `httpx`, `websockets`, `certifi` (through `httpx`) and `pyarrow` were already there. The heatmap uses the browser's canvas; no chart library is planned.
