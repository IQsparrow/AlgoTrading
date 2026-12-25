# OrderFlow — test plan

Follows `docs/10_TESTING_STRATEGY.md`. Every figure has a test whose input is written by hand and whose answer is worked out by hand. Tests never use the network.

## 1. Levels

| Level | What | State |
|---|---|---|
| Pure functions | Book, delta, CVD, later engines | Built for phase 1 |
| Adapter | Real message shapes through a fake socket and fake HTTP | Built |
| Collector | Loss, disconnect, bad message, rate limit, on a fake adapter | Built |
| API | Sign-in, roles, switch, validation, start, read, stop | Built |
| Screen | States, labels, removal of old prices, roles | Built |
| Live check | Rebuilt book against the exchange's snapshot at the same update id | Done by hand, results in `REPOSITORY_ANALYSIS.md` section 6 |
| Long run | 24 h, then a week, with `scripts/orderflow_check.py` | Started 25 December; phase 13 |

## 2. Built tests

| File | Covers |
|---|---|
| `tests/test_orderflow_book.py` | Joining snapshot and stream, old and repeated events, gap, old snapshot, crossed book, empty book, stale, reconnect, bounded buffer, off-grid prices, exact ticks, 3,000 random events with losses against a reference book; known range, edge, refresh, correction, and a price that travels far beyond the first snapshot |
| `tests/test_orderflow_quality.py` | One fault, one entry; end; lost trades; limit of the list |
| `tests/test_orderflow_check.py` | The long-run watcher: report and a short run |
| `tests/test_orderflow_flow.py` | Delta and CVD by minute, long bars equal short bars, session and rolling CVD, quiet bars, duplicate, late trade, missing trades, outages, totals after old bars are dropped, large trades without look-ahead |
| `tests/test_orderflow_binance.py` | Contract choice, documented addresses, aggressor side, refused messages, rate limit, clock offset, no order method on any adapter |
| `tests/test_orderflow_collector.py` | Valid book, rebuild after a loss, reconnect, bad message, wait as asked, lost trades, timed check and correction, failed check, early renewal, chosen contract, routes, start after a restart |
| `tests/test_orderflow_heatmap.py` | Known answers, end of a second, unknown kept apart from zero, rows only when wholly known, one hour kept, stream without repeats or losses, late trade |
| `tests/test_orderflow_ws.py` | Sign-in first and in time, ended sign-in, other origin, wrong requests, four sockets, sequence, change of contract, and a real server with a client that stops reading |
| `tests/test_orderflow_footprint.py` | Rows, sums, POC and its tie, both kinds of imbalance, stacks, ends of the bar, longer bars, missing trades |
| `tests/test_orderflow_recorder.py` | Packing, files by the hour, cut-off files, book rebuilt from the files, crash and the next start, full queue, full disk, database away, lost trades fetched, also across a restart, clean-up with pins, bars proven whole, routes and roles |
| `tests/test_orderflow_replay.py` | Replay equals live byte for byte, twice, with lost updates, lost trades and cut lines; a jump equals playing; nothing from after the clock; two recordings joined; trades fetched after a restart; play, speed, pause, skip, end; the newest jump wins; deleted file; one replay a person; routes, ownership and the socket |
| `tests/test_orderflow_profile.py` | Value area with ties and empty prices, VWAP, anchor, midnight, developing POC, sums against the trades, no look-ahead, what the trade numbers prove, stored and running minutes joined after a restart, routes |
| `tests/test_orderflow_walls.py` | Threshold and minimum time, traded against withdrawn, a book that follows its trade, replenishment, persistence, a moved wall, holes in book and trades, each part of the score, sums, nothing early |
| `tests/test_orderflow_structure.py` | Gaps and their state, swings, BOS and CHoCH, divergence and absorption candidates, missing trades, nothing known early |
| `tests/test_orderflow_walls_api.py` | Routes, alert rules and who may set them, throttle, no channel, words that no alert may use |
| `tests/test_strategy_orderflow.py` | Document 1.7: round trip, defaults, limits, older versions, unchanged hashes of older documents, every other engine refuses it |
| `tests/test_orderflow_rules.py` | Each figure against an answer worked out by hand, unknown figures and their reason, nothing known early, live equals replay, routes, roles, one alert when rules come to hold |
| `lib/ruleTree.test.ts`, `lib/orderflowRules.test.ts`, `components/RuleGroupEditor.test.tsx` | Groups at any depth, rules in words, a nested strategy built without typing a code |
| `components/orderflow/StrategyTab.test.tsx` | Readings and reasons, bars at which rules came to hold, alert for owner and member, replay without alert, no claims |
| `tests/test_orderflow_dom.py` | Ladder against the book, unknown against empty, wider rows, balance |
| `tests/test_orderflow_streams.py` | Footprint and ladder messages: only what changed, parts, a new contract, a held centre |
| `lib/footprint.test.ts` | Bars, stacks, short quantities, first view, following, picture of the three views, arrows |
| `components/orderflow/FootprintTab.test.tsx` | Bars and rows as text, settings, larger rows when needed, new width, pause |
| `components/orderflow/DomTab.test.tsx` | Ladder, unknown prices, balance, no button, nothing old without a book or a connection |
| `components/orderflow/DataHealthTab.test.tsx` | Switch, running, failed and waiting recording, disk, faults, pin, member role, server failure |
| `lib/savePicture.test.ts` | The title above the picture and the file name |
| `api/orderflowSocket.test.ts` | Token never in the address, lost message, waiting times, silence, close codes |
| `lib/flowHeatmap.test.ts`, `lib/flowHeatmapDraw.test.ts` | Geometry, colour scales, picture, trade marks, blank chart without data |
| `components/orderflow/HeatmapTab.test.tsx` | Largest rows as text, settings, pause and back to live, lost connection |
| `lib/flowMarks.test.ts`, `components/chart/flowMarksPrimitive.test.ts`, `components/orderflow/flowChart.test.ts` | What is drawn and where, the list of gaps and candidates, the view that grows with new bars |
| `components/orderflow/WallsTab.test.tsx` | Nearest walls, traded against withdrawn, settings, layers, unproven book, error, alerts for owner and member, no claims |
| `tests/test_log_redaction.py` | WebSocket frames are never logged |
| `components/orderflow/OrderFlowPanel.test.tsx` | Start, figures, no prices while unproven, simulated label, member role, server failure, contract choice, faults |

## 3. Known answers for later figures

| Figure | Input | Answer |
|---|---|---|
| Session CVD | Delta +5 at 23:59 UTC, -2 at 00:00 UTC | +5, then -2 |
| Rolling CVD, 2 min | Deltas +1, +2, +4 | +1, +3, +6 |
| Delta % | Buy 3, sell 1; then no trades | 50.0; none |
| Footprint | Buy 2 and sell 1 at 100; buy 3 at 101 | Volume 3 and 3, delta +1 and +3 |
| POC, tie | Rows 100: 5, 101: 5, 102: 1 | 101 (nearest the middle, 101) |
| Value area 70% | Rows 1: 10, 2: 20, 3: 40, 4: 20, 5: 10 | Rows 3 and one neighbour hold 60, both hold 80: VAL 2, VAH 4 |
| Developing POC | Volume 5 at 100; then 6 at 101 | 100, then 101 |
| VWAP | 100 × 1, 103 × 2 | 102 |
| Anchored VWAP | The same, anchored at the second trade | 103 |
| Imbalance, r = 3 | Buy 9 and sell 3; buy 8 and sell 3 | Yes; no |
| Diagonal imbalance | Buy 9 at 101, sell 3 at 100 | Buy imbalance at 101 |
| Stacked | Three rows in a row; two rows | Yes; no |
| DOM imbalance | Bids 30, asks 10 | +0.5 |
| Spread, mid | 3643.49 and 3643.50 | 0.01, 3643.495 |
| Concentration | Rows 10, 10, 60, 20 | 0.6 |
| Withdrawal | 50 falls to 10 while 15 trades | 25 withdrawn |
| Replenishment | 50, 20 trades, back to 45 within T | 15 |
| Persistence | Above the threshold from 10 s to 25 s | 15 s |
| Migration | 100 at 3640 ends; 90 at 3641 after 1 s; the same after T | Migrated; not |
| Wall distance, score | Wall 20 ticks under the mid | 20; each part of the score tested alone |
| Large trade | 99 trades of 1 and one of 50 | The one of 50 |
| FVG | Bar 1 high 100, bar 3 low 102 | Zone 100 to 102, known at the close of bar 3; low 101 later: partly; low 100: filled |
| Swing high, N = 2 | Highs 1, 2, 5, 3, 2 | 5, known at the fifth bar |
| BOS, CHoCH | Uptrend, close above the last high; close below the last low | BOS; CHoCH |
| Divergence candidate | Price highs 10, 11; CVD highs 8, 6 | Bearish candidate, known when the second swing is known |
| Absorption candidate | 100 bought at one price, move 0 ticks; the same with 20 ticks | Yes; no |
| Basis | Perpetual 3645, spot 3640 of the same second; spot 10 s old | +5; none |

**AI analyst (phase 11), with a scripted AI:** figures worked out by hand; the table equals the rules engine; missing trades; no look-ahead; invented, rounded, computed and shortened numbers; an invented time; evidence without a figure, with an unknown one or with one that is not known; words that claim or instruct; one repair, then rejected; refused by the provider; cut off; a feed that is not usable makes no AI call; another person's strategy; the table of a replay ends at its clock.

**Paper trading and backtests (phase 12):** fills worked out by hand (one level, several levels, thin book); fees and funding of both sides; size from the stop and the capital; a stop, a trailing stop and a target; a gap through the stop; the delay; the risk refusals (size, daily loss, data quality, no quote) and that they open nothing and are told once; an entry that is late or waits too long; the same bar twice (also after a restart); a slow check does not change the result; the report; a live run and two backtests of the same time give equal trades, notes and fingerprint; unrecorded time is named and nothing opens in it; the kill switch; a database failure; the routes (own runs only); cancel; a dead process; the AI review with a scripted AI. The INR paper tests are unchanged.

## 4. Rules tested in every phase

- **No look-ahead.** Running an engine on the first n events gives the same result as the full run cut at n.
- **Same input, same bytes.** Two replays match, and a replay matches the live engine.
- **Sums hold.** Footprint rows add up to the bar, bars to the profile, delta to CVD.
- **Nothing hidden.** Every injected loss appears in a counter, in the status and in the stored gaps.
- **Nothing mixed.** Two instruments or a simulated and a real source never share a total.
- **No orders.** No order-flow code imports a broker or order module.
- **Risk is last.** From phase 12, a refused signal opens nothing.

## 5. Failures to inject

Lost, repeated, late and reordered events; crossed book; bad JSON; unknown fields; missing fields; socket closed; silence; HTTP 418, 429, 500; slow snapshot; clock ahead and behind; full queue; full disk; restart during a write; browser that reads too slowly; expired sign-in on an open WebSocket.

## 6. Performance limits

| Measure | Limit | Phase 1 |
|---|---|---|
| One depth change applied | Under 1 ms | 0.12 ms |
| Answer of the feed route's engine part | Under 5 ms | 0.4 ms |
| Collector on one core | Under 30% | 0.9% |
| Arrival delay, typical | Under 500 ms | 117 ms |
| Heatmap | 30 frames a second or better | 55 to 59, measured in phase 4 (OF-403) |
| Footprint, 60 dense bars | 30 frames a second or better | 60, measured in phase 5 (OF-502) |
| Volume profile after a change of range | Under 200 ms | About 100, measured in phase 8 (OF-803) |
| Memory over 24 h | Flat after the first hour | Phase 2; the server (not the collector) is sampled each minute from 26 Dec, week-long run open (OF-1301) |
| Engines on recorded time (phase 13) | Many times the busiest second ever recorded | 9,077 events a second, 103 times the busiest recorded second (88); 3 recorded hours in 9 s (1,170 times real time) |
| A replay at 60 times, beside the live feed | Live delay and screens unchanged | Live delay p50 126 ms, p95 at most 193 ms (before: 123, 177); the feed route answered in 11 ms (median) throughout |
| A backtest of real time (phase 12) | Does not slow the feed; a day in minutes | 2.5 recorded hours with a strategy in 13 s, in its own process at low priority |
| Memory of a replay or backtest | Bounded per recorded day | About 9 MB per recorded hour after the first (about 200 MB for a day, extrapolated; re-measure on the first whole recorded day) |
| Server at rest, feed and recording on | Collector under 30 % of a core | 312 MB, about 2 % of a core, 31 open files (26 Dec 01:14) |

## 7. Commands

```bash
cd backend && .venv/bin/python -m pytest -q tests/test_orderflow_book.py tests/test_orderflow_flow.py tests/test_orderflow_binance.py tests/test_orderflow_collector.py
```

```bash
cd frontend && npx vitest run src/components/orderflow
```

`make check` runs everything.
