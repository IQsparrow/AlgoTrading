# OrderFlow — task tracker

Status: TODO, IN_PROGRESS, BLOCKED, REVIEW, TESTED, COMPLETED. Update a task when its state changes. A task is COMPLETED only when its tests ran and the result is written here.

## Now

Phases 3 to 13 are built and tested, except the VPS part of phase 13. The AI analyst has not given a real answer yet: that needs the owner's AI key (Settings, AI). Two long runs are still open: OF-204 ends on 29 December 2026, and the first full recorded day (phase 6, started 25 December 22:15 IST) has to be checked for unexplained gaps. Next: the VPS (OF-103, OF-1302) and the two long runs.

| Phase | Tasks | State |
|---|---|---|
| 0 Repository analysis and architecture | 2 | 2 COMPLETED |
| 1 Instrument discovery and data proof of concept | 5 | 3 COMPLETED, 1 BLOCKED, 1 TODO |
| 2 Collector, snapshot, book reconstruction | 4 | 3 COMPLETED, 1 IN_PROGRESS |
| 3 Trade normalisation and core calculations | 4 | 4 COMPLETED |
| 4 Heatmap MVP | 3 | 3 COMPLETED |
| 5 Footprint and DOM | 3 | 3 COMPLETED |
| 6 Database and historical recording | 4 | 3 COMPLETED, 1 TESTED (full day open) |
| 7 Replay | 2 | 2 COMPLETED |
| 8 Volume profile and advanced indicators | 3 | 3 COMPLETED |
| 9 Liquidity walls and fair value gaps | 3 | 3 COMPLETED |
| 10 Strategy builder | 3 | 3 COMPLETED |
| 11 AI analyst | 2 | 2 TESTED (first real answer open) |
| 12 Paper trading and backtesting | 3 | 3 TESTED |
| 13 QA, performance, deployment | 2 | 1 TESTED (week live open), 1 BLOCKED (VPS) |

## Phase 0 — Repository analysis and architecture

### OF-001

| Field | Value |
|---|---|
| ID | OF-001 |
| Phase | 0 |
| Task name | Analyse the repository |
| Description | Find what exists, what to reuse and where to connect |
| Dependencies | None |
| Files affected | docs/orderflow/REPOSITORY_ANALYSIS.md |
| Acceptance criteria | Existing parts, integration points and limits are named with their files |
| Test cases | Paths checked against the tree |
| Status | COMPLETED |
| Blockers | None |
| Verification result | Written 2026-12-25 |

### OF-002

| Field | Value |
|---|---|
| ID | OF-002 |
| Phase | 0 |
| Task name | Write the design documents |
| Description | Architecture, API, database, tests, plan, tracker |
| Dependencies | OF-001 |
| Files affected | docs/orderflow/*.md |
| Acceptance criteria | All seven documents exist and agree with each other |
| Test cases | Read-through against the request |
| Status | COMPLETED |
| Blockers | None |
| Verification result | Approved by the owner 2026-12-25 |

## Phase 1 — Instrument discovery and data proof of concept

### OF-101

| Field | Value |
|---|---|
| ID | OF-101 |
| Phase | 1 |
| Task name | Find the gold perpetual and check the public feed |
| Description | Read the contract list, open depth and trades without a key |
| Dependencies | OF-001 |
| Files affected | backend/app/orderflow/adapters/binance.py |
| Acceptance criteria | The contract, tick, step and addresses are confirmed live |
| Test cases | test_orderflow_binance.py |
| Status | COMPLETED |
| Blockers | None |
| Verification result | XAUUSDT found; both streams open from this Mac |

### OF-102

| Field | Value |
|---|---|
| ID | OF-102 |
| Phase | 1 |
| Task name | Collector with book, trades and health |
| Description | Snapshot, sequence check, delta, CVD, reconnect, mock source, routes |
| Dependencies | OF-101 |
| Files affected | backend/app/orderflow/, backend/app/api/orderflow_feed.py, app/main.py, app/core/config.py, app/core/logging.py, .env.example |
| Acceptance criteria | Faults are noticed and shown; the rebuilt book equals the exchange's |
| Test cases | test_orderflow_book.py, _flow.py, _binance.py, _collector.py, test_log_redaction.py |
| Status | COMPLETED |
| Blockers | None |
| Verification result | Backend suite 1,752 passed, 7 skipped; the new tests also pass on Python 3.11. Live: 602 s, 16 of 16 book comparisons equal, no gap |

### OF-103

| Field | Value |
|---|---|
| ID | OF-103 |
| Phase | 1 |
| Task name | Check the feed from the VPS and over a weekend |
| Description | Same check from the server's network; quiet hours and holidays |
| Dependencies | OF-102 |
| Files affected | None |
| Acceptance criteria | A written result for access, delay and quiet periods |
| Test cases | Live check |
| Status | BLOCKED |
| Blockers | Needs the owner's VPS; the command is ready: `python -m scripts.orderflow_check --minutes 10` |
| Verification result | VPS not run. The weekend part is covered by the run of OF-204 |

### OF-104

| Field | Value |
|---|---|
| ID | OF-104 |
| Phase | 1 |
| Task name | Candles from the venue |
| Description | Build subscribe_candles to check our bars against the exchange's |
| Dependencies | OF-102 |
| Files affected | adapters/binance.py, adapters/mock.py |
| Acceptance criteria | One hour of our volume equals the exchange's candles |
| Test cases | Known messages; live comparison |
| Status | TODO |
| Blockers | None |
| Verification result | Not started; the method says it is not built |

### OF-105

| Field | Value |
|---|---|
| ID | OF-105 |
| Phase | 1 |
| Task name | Development panel |
| Description | Source, state, book, delta, CVD, health; owner starts and stops |
| Dependencies | OF-102 |
| Files affected | frontend/src/api/orderflowFeed.ts, components/orderflow/, lib/nav.ts, components/shell/AppShell.tsx |
| Acceptance criteria | Works at 1440 and 390 px; no old price stays after a failure |
| Test cases | OrderFlowPanel.test.tsx, nav.test.ts, AppShell.test.tsx |
| Status | COMPLETED |
| Blockers | None |
| Verification result | Walked on live and mock data at both widths, 2026-12-25 |

## Phase 2 — Collector, snapshot, book reconstruction

### OF-201

| Field | Value |
|---|---|
| ID | OF-201 |
| Phase | 2 |
| Task name | Instrument routes |
| Description | List and choose instruments through the API |
| Dependencies | OF-002 |
| Files affected | backend/app/orderflow/registry.py, service.py, api/orderflow_feed.py, OrderFlowPanel.tsx |
| Acceptance criteria | Tick, step, multiplier and source returned for each |
| Test cases | test_orderflow_collector.py (routes), OrderFlowPanel.test.tsx |
| Status | COMPLETED |
| Blockers | None |
| Verification result | Three real contracts listed and one running on screen, 2026-12-25 |

### OF-202

| Field | Value |
|---|---|
| ID | OF-202 |
| Phase | 2 |
| Task name | Start with the application |
| Description | Remember the owner's choice; start after a restart |
| Dependencies | OF-201 |
| Files affected | backend/app/orderflow/preference.py, service.py, app/main.py; one row in system_controls, no migration |
| Acceptance criteria | A restart brings the same feed back; the switch still stops it |
| Test cases | test_the_feed_comes_back_after_a_restart_until_it_is_stopped |
| Status | COMPLETED |
| Blockers | None |
| Verification result | Backend restarted with the feed on: back by itself. Stop is remembered (test) |

### OF-203

| Field | Value |
|---|---|
| ID | OF-203 |
| Phase | 2 |
| Task name | Quality log, known range and book check |
| Description | Keep the last 500 faults with cause and end; renew the snapshot; compare the book with the exchange's |
| Dependencies | OF-102 |
| Files affected | backend/app/orderflow/quality.py, book.py, collector.py, types.py, adapters/binance.py |
| Acceptance criteria | Each injected fault appears once with its cause; no level is missing when the price travels |
| Test cases | test_orderflow_quality.py, test_orderflow_book.py, test_orderflow_collector.py |
| Status | COMPLETED |
| Blockers | None |
| Verification result | Real 42 s outage listed once and repaired; whole book equal in 8 of 8 live checks. With the range guard off, the travel test fails on a missing level |

### OF-204

| Field | Value |
|---|---|
| ID | OF-204 |
| Phase | 2 |
| Task name | Long run (84 hours) |
| Description | Measure size, delay, CPU, memory and gaps over the weekend and all of Monday |
| Dependencies | OF-202, OF-203 |
| Files affected | backend/scripts/orderflow_check.py; output in data/orderflow/ (not in git) |
| Acceptance criteria | Every gap explained and repaired; memory flat |
| Test cases | test_orderflow_check.py; the run itself |
| Status | IN_PROGRESS |
| Blockers | The Mac must stay awake and Docker running |
| Verification result | Started 2026-12-25 20:13 IST in container `ragent-orderflow-check`; ends 2026-12-29 about 08:13 IST |

## Phase 3 — Trade normalisation and core calculations

### OF-301

| Field | Value |
|---|---|
| ID | OF-301 |
| Phase | 3 |
| Task name | Delta for chosen intervals |
| Description | 1 s to 1 h bars from one set of trades |
| Dependencies | OF-203 |
| Files affected | orderflow/flow.py, collector.py |
| Acceptance criteria | Longer bars equal the sum of shorter ones |
| Test cases | TEST_PLAN section 3 |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: ten bar lengths from the same trades; 4,000 random trades across midnight UTC add up in every length. Real data: two hours (08:48 and 13:48 UTC, 5,390 trades) equal the exchange's 1-minute candles in all 120 minutes: volume, buy volume, open, high, low, close |

### OF-302

| Field | Value |
|---|---|
| ID | OF-302 |
| Phase | 3 |
| Task name | Session and rolling CVD |
| Description | Reset at 00:00 UTC; last N minutes |
| Dependencies | OF-301 |
| Files affected | orderflow/flow.py |
| Acceptance criteria | Known answers match |
| Test cases | TEST_PLAN section 3 |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: known answers match; the CVD says so when the feed began after its starting point or trades are missing |

### OF-303

| Field | Value |
|---|---|
| ID | OF-303 |
| Phase | 3 |
| Task name | Large trades |
| Description | Rolling 99th percentile |
| Dependencies | OF-301 |
| Files affected | orderflow/flow.py |
| Acceptance criteria | Threshold uses earlier trades only |
| Test cases | Known answers; no look-ahead |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: known answers match; adding later trades changes no earlier result. In the two real hours 66 of 5,390 trades were large. Live: a sale of 13.480 XAU against a threshold of 6.270 |

### OF-304

| Field | Value |
|---|---|
| ID | OF-304 |
| Phase | 3 |
| Task name | Trade, delta and CVD routes and tab |
| Description | REST and the Delta and CVD tab |
| Dependencies | OF-302, OF-303 |
| Files affected | api/orderflow_feed.py, components/orderflow/, lib/flowPlot.ts, lib/nav.ts |
| Acceptance criteria | Gaps are marked on the chart |
| Test cases | Route and screen tests |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: route and screen tests pass; walked on live data at 1440 and 390 px; the live minutes equal the exchange's candles |

## Phase 4 — Heatmap MVP

### OF-401

| Field | Value |
|---|---|
| ID | OF-401 |
| Phase | 4 |
| Task name | WebSocket |
| Description | Sign-in by first message, channels, newest state only |
| Dependencies | OF-204 |
| Files affected | api/orderflow_ws.py, orderflow/stream.py, main.py, nginx.conf, vite.config.ts, api/orderflowSocket.ts |
| Acceptance criteria | A slow client never delays the book |
| Test cases | Auth, origin, slow client, sequence |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: 15 server tests and 7 browser tests pass. A real server with a client that stops reading: the longest pause of the program stayed under 0.25 s and the client was closed. Walked on the live feed |

### OF-402

| Field | Value |
|---|---|
| ID | OF-402 |
| Phase | 4 |
| Task name | Heatmap engine |
| Description | Resting quantity per second and price row; unknown kept apart from zero |
| Dependencies | OF-204 |
| Files affected | orderflow/heatmap.py, orderflow/collector.py |
| Acceptance criteria | Known answers match |
| Test cases | Hand-made book sequence |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: known answers match. Live: a second book, built apart from the app from the exchange's stream, equalled the app's columns in 50 of 50 seconds over 630 price levels |

### OF-403

| Field | Value |
|---|---|
| ID | OF-403 |
| Phase | 4 |
| Task name | Canvas heatmap |
| Description | Zoom, pan, pause, palettes, percentile and log scale, bubbles, screenshot |
| Dependencies | OF-401, OF-402 |
| Files affected | components/orderflow/HeatmapTab.tsx, lib/flowHeatmap.ts, lib/flowHeatmapDraw.ts, lib/nav.ts, styles.css |
| Acceptance criteria | 30 frames a second for 30 minutes; memory flat |
| Test cases | Geometry tests; measured run |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: 30 minutes in Chrome with a stand-in feed at the largest load (3,600 seconds of 800 rows, 1,400 px wide at double density): 55 frames a second while dragging, 59 while zooming and live, 99 of 100 frames within 33 ms, worst 100 ms. Memory 10 to 12 MB plus 18 MB of data, the same at the start and the end. Walked on live data at 1440 and 390 px, dark and light |

## Phase 5 — Footprint and DOM

### OF-501

| Field | Value |
|---|---|
| ID | OF-501 |
| Phase | 5 |
| Task name | Footprint engine |
| Description | Volume per price row, POC, imbalances |
| Dependencies | OF-301 |
| Files affected | orderflow/footprint.py, orderflow/collector.py, orderflow/flow.py, orderflow/stream.py, api/orderflow_ws.py |
| Acceptance criteria | Rows add up to the bar |
| Test cases | TEST_PLAN section 3 |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: known answers match and rows add up to the bar in every tested bar. Live, against the exchange's own trade history and candles, in rows of 0.01: 53 of 53 rows, 11 of 11 candles (10 of one minute, 1 of five) and every POC equal. The market was quiet (726 trades), so no live bar was dense. Cost with a simulated day of 700,000 trades: 4.3 µs a trade, about 30 MB |

### OF-502

| Field | Value |
|---|---|
| ID | OF-502 |
| Phase | 5 |
| Task name | Footprint tab |
| Description | Bid×ask, volume and delta views |
| Dependencies | OF-501, OF-401 |
| Files affected | components/orderflow/FootprintTab.tsx, useChartCanvas.ts, lib/footprint.ts, lib/footprintDraw.ts, lib/savePicture.ts, api/orderflowSocket.ts, lib/nav.ts, styles.css |
| Acceptance criteria | Readable at 390 px |
| Test cases | Screen tests |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: logic, picture and screen tests pass. Two bars with readable numbers fit at 390 px. Walked live at 1440 and 390 px, dark and light; a dense market was looked at with made-up bars. 60 dense bars: 60 frames a second while dragging, worst 49 ms. The heatmap, whose chart handling is now shared, still draws at 58 |

### OF-503

| Field | Value |
|---|---|
| ID | OF-503 |
| Phase | 5 |
| Task name | DOM engine and tab |
| Description | Ladder, traded quantity, imbalance |
| Dependencies | OF-401 |
| Files affected | orderflow/dom.py, orderflow/stream.py, components/orderflow/DomTab.tsx, styles.css |
| Acceptance criteria | Ladder equals the book; no order button |
| Test cases | Known answers; screen tests |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: known answers and screen tests pass; a test asserts that the tab has no button. Live, against a second book built apart from the app from the exchange's stream: 101 of 101 ladders equal, quantities and balance at the same moment |

## Phase 6 — Database and historical recording

### OF-601

| Field | Value |
|---|---|
| ID | OF-601 |
| Phase | 6 |
| Task name | Tables |
| Description | Migration for instruments, sessions, files, totals and quality events |
| Dependencies | OF-204 |
| Files affected | app/db/models.py, migrations/versions/0028_orderflow_recording.py |
| Acceptance criteria | Up, down and up again on a copy |
| Test cases | Migration test |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: up, down and up again on an empty Postgres copy; Alembic finds no difference from the models. Applied to the real database, which only got new tables. The owner confirmed the terms and the storage choice (D144) |

### OF-602

| Field | Value |
|---|---|
| ID | OF-602 |
| Phase | 6 |
| Task name | Recorder |
| Description | Bounded queue, Parquet files, index, hash |
| Dependencies | OF-601 |
| Files affected | orderflow/recorder.py, files.py, packing.py, collector.py, service.py, preference.py, main.py, infra/docker-compose*.yml |
| Acceptance criteria | A crash loses the open file at most, and says so |
| Test cases | Restart, full queue, full disk |
| Status | TESTED |
| Blockers | None |
| Verification result | 2026-12-25: tests pass for restart, full queue, full disk and a database that is away. Live from Binance with three hard stops and one normal restart: the files of all four ended recordings rebuild the book without a gap, 349 trades with no number missing, 5 of 5 whole minutes equal to Binance's candles. A hard stop lost under a second of events and about 5 s until the feed was back; each is listed. Found and fixed on the way: the container never passed the stop signal on, so every restart was a hard stop. Still open: one full recorded day |

### OF-603

| Field | Value |
|---|---|
| ID | OF-603 |
| Phase | 6 |
| Task name | Retention and Data health tab |
| Description | Daily clean-up, disk limits, screen |
| Dependencies | OF-602 |
| Files affected | orderflow/recorder.py, orderflow/history.py, api/orderflow_history.py, components/orderflow/DataHealthTab.tsx, faults.tsx, api/orderflowRecording.ts |
| Acceptance criteria | Pinned sessions stay; low disk stops the recording |
| Test cases | Clock and disk fakes |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: tests with a moved clock and a faked disk pass: a pinned recording keeps everything, too little space ends the recording with the reason. Walked at 1440 and 390 px, dark and light |

### OF-604

| Field | Value |
|---|---|
| ID | OF-604 |
| Phase | 6 |
| Task name | Trade backfill |
| Description | Fill lost trades from the exchange's history, marked |
| Dependencies | OF-602 |
| Files affected | orderflow/collector.py, flow.py, adapters/binance.py |
| Acceptance criteria | Ids are unbroken after the fill; depth stays a gap |
| Test cases | Known gap |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: known gaps are filled and marked, a refused request is tried again, and trades between two recordings are fetched. Live: 178 trades fetched after four restarts, no number missing. Lost order book updates stay a gap |

## Phase 7 — Replay

### OF-701

| Field | Value |
|---|---|
| ID | OF-701 |
| Phase | 7 |
| Task name | Replay engine |
| Description | Virtual clock; recorded files as an adapter |
| Dependencies | OF-602 |
| Files affected | orderflow/recorded.py (events from the files), orderflow/replay.py (engine, player), collector.py (one method per event, used by live and replay), flow.py |
| Acceptance criteria | Replay equals live, twice |
| Test cases | Byte comparison |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: with a feed that lost updates and trades and dropped the line twice, the replay's state and screen messages are the same bytes as the live feed's, twice. A jump shows what playing to that moment shows; nothing from after the clock is ever visible. Real recordings (5 parts, 19 minutes, 955 trades): two replays equal; 1,091 of 1,091 shared heatmap seconds (3.26 million cells) and all 20 footprint minutes equal what the live feed stored, one minute being split over a restart. 19 minutes replay in 0.8 s at full speed. Not measured yet: a busy whole day |

### OF-702

| Field | Value |
|---|---|
| ID | OF-702 |
| Phase | 7 |
| Task name | Replay tab |
| Description | Play, pause, seek, speed; clearly marked |
| Dependencies | OF-701, OF-403 |
| Files affected | api/orderflow_replay.py, api/orderflow_ws.py, api/orderflow_feed.py, orderflow/stream.py, components/orderflow/ReplayTab.tsx, OrderFlowPanel.tsx and the four chart tabs, api/orderflowReplay.ts, api/orderflowSocket.ts |
| Acceptance criteria | Live and replay never share a screen state |
| Test cases | Screen tests |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: route, socket and screen tests pass. Walked on real recordings: play, 60×, pause, one minute back, jump to the start, end of the day, all four views; 390, 949 and 1440 px, dark and light. During a 60× replay the server's loop was late by 3 ms in 95 of 100 checks, once by 178 ms |

## Phase 8 — Volume profile and advanced indicators

### OF-801

| Field | Value |
|---|---|
| ID | OF-801 |
| Phase | 8 |
| Task name | Profile engine |
| Description | Fixed, visible, session; POC, VAH, VAL, developing POC |
| Dependencies | OF-602 |
| Files affected | orderflow/profile.py, footprint.py, history.py, api/orderflow_profile.py |
| Acceptance criteria | Total equals volume |
| Test cases | TEST_PLAN section 3 |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: known answers of the test plan pass; the rows add up to the trades for three row sizes; every developing POC equals the profile of the trades up to that bar. Stored minutes and the ones in memory join without counting twice, also over a restart. Real data: 31 of 31 whole minutes have exactly Binance's volume and quote volume. A very busy day (150 prices every minute): 43 ms for a profile, 60 ms for 500 bars, off the feed's loop. No helper is shared with the Indian order flow: that one has no value area |

### OF-802

| Field | Value |
|---|---|
| ID | OF-802 |
| Phase | 8 |
| Task name | VWAP and anchored VWAP |
| Description | From session start or an anchor |
| Dependencies | OF-602 |
| Files affected | orderflow/profile.py, api/orderflow_profile.py |
| Acceptance criteria | Known answers match |
| Test cases | TEST_PLAN section 3 |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: known answers pass, also over midnight UTC and with an anchor on the day before. Real data: the VWAP of 31 minutes equals Binance's quote volume divided by volume in every digit. An anchor is cut to its minute |

### OF-803

| Field | Value |
|---|---|
| ID | OF-803 |
| Phase | 8 |
| Task name | Volume profile tab |
| Description | Reuse the existing profile drawing |
| Dependencies | OF-801, OF-802 |
| Files affected | components/orderflow/ProfileTab.tsx, ProfileChart.tsx, lib/flowProfile.ts, components/chart/volumeProfilePrimitive.ts, ReplayTab.tsx |
| Acceptance criteria | Range changes redraw under 200 ms |
| Test cases | Screen tests |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: screen tests pass. Walked live and in a replay at 390 and 1440 px, dark and light. After the visible range changes, new figures are on screen in about 100 ms. Found and fixed on the way: a narrower window pushed most bars out of view |

## Phase 9 — Liquidity walls and fair value gaps

### OF-901

| Field | Value |
|---|---|
| ID | OF-901 |
| Phase | 9 |
| Task name | Wall engine |
| Description | Threshold, life, events, score |
| Dependencies | OF-602 |
| Files affected | orderflow/walls.py, collector.py, api/orderflow_walls.py |
| Acceptance criteria | Withdrawn and traded quantity are told apart |
| Test cases | TEST_PLAN section 3 |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: known answers pass; the parts of the quantity add up for every wall; no event changes or comes early; a replay gives the same walls as the live feed, byte for byte. Real gold, 32 minutes: 30 walls, 17 ended (13 withdrawn, 2 traded, 2 not known because of a restart). Cost 0.14 ms for each second of the book |

### OF-902

| Field | Value |
|---|---|
| ID | OF-902 |
| Phase | 9 |
| Task name | Fair value gaps and structure |
| Description | Zones, swings, BOS, CHoCH, candidates |
| Dependencies | OF-802 |
| Files affected | orderflow/structure.py, api/orderflow_walls.py |
| Acceptance criteria | Every figure carries its known time |
| Test cases | No look-ahead test |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: known answers pass. Cutting 400 random bars at three places gives exactly what was known by then. Real gold: gaps, BOS and a divergence candidate look right on the chart; no absorption candidate has been seen on real data yet, only in tests |

### OF-903

| Field | Value |
|---|---|
| ID | OF-903 |
| Phase | 9 |
| Task name | Walls tab and alerts |
| Description | List, chart marks, alerts through the existing service |
| Dependencies | OF-901 |
| Files affected | components/orderflow/WallsTab.tsx, WallsChart.tsx, WallAlertsPanel.tsx, flowChart.ts, components/chart/flowMarksPrimitive.ts, lib/flowMarks.ts, orderflow/alerts.py, app/alerts |
| Acceptance criteria | Wording follows ARCHITECTURE section 8 |
| Test cases | Screen and alert tests |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: screen, drawing and alert tests pass, one of them on forbidden claims in the texts. Walked live and in a replay at 390 and 1440 px, dark and light. On the live feed one real alert came for a new wall; the eight walls already there at the start raised none. Other kinds of alert were seen in tests only, and no message was sent because no channel is set up |

## Phase 10 — Strategy builder

### OF-1001

| Field | Value |
|---|---|
| ID | OF-1001 |
| Phase | 10 |
| Task name | Rule document 1.7 |
| Description | Order-flow condition node |
| Dependencies | OF-901, OF-902 |
| Files affected | app/strategies/dsl.py, orderflow.py, engine.py, validator.py, checks_v15.py; the refusal in backtest, sweep, paper, live, fx, mt5 and chart signals; docs/06 |
| Acceptance criteria | 1.0 to 1.6 documents unchanged; other engines refuse 1.7 |
| Test cases | Round trip, refusals, hash |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: a 1.7 document round-trips with every setting filled in; seven other paths refuse it; the hashes of all older templates equal those of the committed code |

### OF-1002

| Field | Value |
|---|---|
| ID | OF-1002 |
| Phase | 10 |
| Task name | Builder screen |
| Description | Conditions by list, with AND, OR and groups |
| Dependencies | OF-1001 |
| Files affected | components/RuleGroupEditor.tsx, StrategyForm.tsx, StrategyStudio.tsx, lib/ruleTree.ts, orderflowRules.ts, strategyBuilder.ts, strategyForm.ts |
| Acceptance criteria | Built without typing a code |
| Test cases | Screen tests |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: a strategy with nested groups and order-flow rules was built and saved in the browser from lists; only numbers were typed. Short rules start as the mirror. Walked at 390 and 1440 px, dark and light. A new Forex strategy starts without Indian entry hours. Also fixed: hidden table titles let the whole page scroll into empty space |

### OF-1003

| Field | Value |
|---|---|
| ID | OF-1003 |
| Phase | 10 |
| Task name | Rule evaluation: analysis and alert |
| Description | Checks a saved version on the bars of the live feed or a replay; tells the owner when entry rules come to hold |
| Dependencies | OF-1001 |
| Files affected | orderflow/marks.py, rules.py, strategy_alert.py, service.py, collector.py, api/orderflow_strategy.py, components/orderflow/StrategyTab.tsx, StrategyAlertPanel.tsx |
| Acceptance criteria | Live and replay give the same answer; an unproven figure never meets a rule |
| Test cases | TEST_PLAN section 2 |
| Status | COMPLETED |
| Blockers | None |
| Verification result | 2026-12-25: every figure passes against answers worked out by hand. Real gold: 222 readings over six 1-minute bars, all figures, equal in the live feed and a replay of it. One real alert came at the bar that ended 23:39 IST and was listed; no message was sent because no channel is set up. An answer takes about 25 ms. VWAP, POC, value area and CVD of the day were "not known" on real data, because recording began in the middle of the day; they are proven in tests only |

## Phase 11 — AI analyst

### OF-1101

| Field | Value |
|---|---|
| ID | OF-1101 |
| Phase | 11 |
| Task name | Facts and answer |
| Description | Small table of figures; answer with evidence, conflicts, quality and uncertainty |
| Dependencies | OF-901 |
| Files affected | orderflow/summary.py, app/ai/orderflow_analysis.py, app/ai/service.py, api/orderflow_analysis.py, api/orderflow_strategy.py |
| Acceptance criteria | Every number is in the facts; stale data gives no reading |
| Test cases | Invented number is refused |
| Status | TESTED |
| Blockers | A first real answer needs the owner's AI key; each question costs tokens |
| Verification result | 2026-12-26: figures equal answers worked out by hand and the rules engine. With a scripted AI, invented, rounded and computed numbers, invented times, evidence without a known figure, and claims or instructions are refused; one repair, then the text is withheld. A feed that is not usable makes no AI call. Real gold: the 52 figures of four 1-minute bars were equal live and in the replay, except the age of three walls that stood before a server restart. No real AI answer was tried |

### OF-1102

| Field | Value |
|---|---|
| ID | OF-1102 |
| Phase | 11 |
| Task name | AI analyst tab |
| Description | Ask, read, see the facts |
| Dependencies | OF-1101 |
| Files affected | components/orderflow/AnalystTab.tsx, OrderFlowPanel.tsx, ReplayTab.tsx, api/orderflowAnalysis.ts, lib/nav.ts, lib/ai.ts, shell/AppShell.tsx |
| Acceptance criteria | Marked as AI; no trade instruction |
| Test cases | Screen tests |
| Status | TESTED |
| Blockers | As OF-1101 |
| Verification result | 2026-12-26: walked on live gold and in a replay at 1440 px, live also at 390 px, in both themes. Marked `AI COMMENTARY`; the figures show without a key; no trade button. The answer card was looked at with a made-up answer, not one from an AI |

## Phase 12 — Paper trading and backtesting

### OF-1201

| Field | Value |
|---|---|
| ID | OF-1201 |
| Phase | 12 |
| Task name | Paper account in USDT |
| Description | Separate currency, fees, funding, tick-driven fills |
| Dependencies | OF-1001, OF-701 |
| Files affected | orderflow/paper.py (new desk, pure), orderflow/runs.py, db/models.py, migration 0029; `app/paper/` is not changed |
| Acceptance criteria | INR results unchanged |
| Test cases | Known fills and fees |
| Status | TESTED |
| Blockers | The fee is an assumption (0.05 % a side, editable); the exact rate of XAUUSDT is not confirmed, so check it on your own account. Funding is an assumed cost every 4 hours, charged to either side |
| Verification result | 2026-12-26: the INR engine was not touched, and its tests are unchanged and pass. The old engine is built for INR, Indian sessions and closed bars, so a desk of its own was written, in USDT, tick-driven: a fill walks the book best price first, then slippage; a stop is a market order; a target fills at its price. Fills, fees, funding, size, trailing stops, daily loss and restart worked out by hand in 36 tests. Only the risk check (`app/paper/risk.py`) is shared |

### OF-1202

| Field | Value |
|---|---|
| ID | OF-1202 |
| Phase | 12 |
| Task name | Signals to paper trades |
| Description | Through the risk engine; duplicate protection |
| Dependencies | OF-1201 |
| Files affected | orderflow/signals.py, orderflow/runs.py, api/orderflow_paper.py, components/orderflow/PaperTab.tsx, RunView.tsx, RunReviewPanel.tsx, AiAnswer.tsx |
| Acceptance criteria | A refused signal opens nothing; stale data gives no signal |
| Test cases | Risk and duplicate tests |
| Status | TESTED |
| Blockers | None |
| Verification result | 2026-12-26: every entry asks `app/paper/risk.check_entry`; a refusal opens nothing and is told once, with its reason. An entry later than 10 s after its bar, or waiting more than 10 s for a proven price, is given up; a gap in the data is named in the reason. The same bar is never taken twice (also after a restart). A real paper run on the live gold feed was started 26 Dec 00:42 IST. The screen was walked at 1440 and 390 px, dark and light |

### OF-1203

| Field | Value |
|---|---|
| ID | OF-1203 |
| Phase | 12 |
| Task name | Backtest on recorded data |
| Description | Same engines, recorded gaps respected |
| Dependencies | OF-1202 |
| Files affected | orderflow/backtest.py (a run in its own process, one at a time), api/orderflow_paper.py |
| Acceptance criteria | Equals live paper on the same day |
| Test cases | Reproducibility test |
| Status | TESTED |
| Blockers | Only closed recording files can be read (end of the hour, or a restart) |
| Verification result | 2026-12-26: a live run and two backtests of the same time gave equal trades, refusals and fingerprint in the test. On real gold, 2.5 recorded hours gave 47 trades in 13 s, and 112 s without a recorded book were named, with nothing opened in them. Live paper from 00:42 to 01:00 IST (26 Dec) gave 6 trades; a backtest of the same recorded time gave the same 6, equal in side, size, entry and exit time and price, fees and result, with 23 s unrecorded and nothing refused. Runs stayed open through several server restarts. No real AI answer was tried |

## Phase 13 — QA, performance, deployment

### OF-1301

| Field | Value |
|---|---|
| ID | OF-1301 |
| Phase | 13 |
| Task name | Load and long run |
| Description | Busy day replayed at higher speed; one week live |
| Dependencies | All |
| Files affected | scripts/orderflow_load.py, scripts/orderflow_backup.py, tests/test_orderflow_load.py, test_orderflow_deploy.py, docs/orderflow/DEPLOYMENT.md |
| Acceptance criteria | Limits in TEST_PLAN section 6 hold |
| Test cases | Measured run |
| Status | TESTED (week live open) |
| Blockers | One week live needs a week; a busy whole day needs the first whole recorded day (after 22:30 IST on 26 Dec) |
| Verification result | 2026-12-26: on 3 recorded hours of real gold the engines took 9,077 events a second, 103 times the busiest recorded second, memory flat between passes. A replay at 60 times beside the live feed left the live delay unchanged (p95 at most 193 ms) and every route fast. A sampler of the running server started on 26 Dec 01:14 IST for a week (`data/orderflow/load-stats.jsonl`, read it with `python -m scripts.orderflow_load report`). All numbers in TEST_PLAN section 6 |

### OF-1302

| Field | Value |
|---|---|
| ID | OF-1302 |
| Phase | 13 |
| Task name | VPS deployment |
| Description | Native Windows run, disk, restart, backup |
| Dependencies | OF-103, OF-1301 |
| Files affected | infra/docker-compose.prod.yml, scripts/orderflow_backup.py, docs/orderflow/DEPLOYMENT.md |
| Acceptance criteria | The feed returns by itself after a reboot |
| Test cases | Reboot walk |
| Status | BLOCKED |
| Blockers | Needs the owner's VPS. The Windows launcher and scheduled task are written down, not run; nothing here has been rebooted |
| Verification result | 2026-12-26, on the Mac: the production file had lost the recordings' folder and had no restart policy; both fixed and tested. Backup run twice on the real recordings (65 files, the second run copied none) and the database; the dump restored into an empty database with equal counts. The feed's own resume after a stop is the OF-202 test. The reboot walk is not done |
