# Indian OrderFlow — progress

Newest first. One entry per piece of work.

## 2026-12-26 — Live heatmap

```text
Phase: 4 Heatmap (live part, before phase 3, at the owner's request)
Task ID: IOF-016 (COMPLETED), IOF-015 (IN_REVIEW: the part that needs recordings is left)
Status: Built and in the app. Checked with the two simulated feeds, not with Upstox.
Summary: One column a second for each contract from memory: visible quantity by price, unknown
  prices left out, quiet seconds marked, gaps where there was no usable book. Tab Heatmap with
  price row, history, colour scale, bid and ask colours, candles, smallest quantity, zoom, pause,
  picture. The gold heatmap's chart handling is now one shared hook used by both.
Files Created: india_orderflow/heatmap.py, tests/test_india_orderflow_heatmap.py; frontend
  IndiaHeatmapTab.tsx, lib/indiaHeatmap.ts (and tests), orderflow/useHeatChart.ts, HeatButtons.tsx;
  05-heatmap-engine.md
Files Modified: india_orderflow/{collector,stream}.py, api/india_orderflow_ws.py; frontend
  orderflow/HeatmapTab.tsx, lib/flowHeatmap.ts, lib/flowHeatmapDraw.ts, api and tests of the Indian
  screens, nav.ts, styles.css; documents
Tests Executed: Full backend suite, ruff, mypy; the India tests on Python 3.11; full frontend
  suite, eslint, tsc, build; memory and time measured; a walk at 1440 and 390 px, 5 and 200 levels.
Tests Passed: Backend 2,262 (7 skipped). Frontend 1,404.
Tests Failed: None.
Known Limitations: Empty at every start of the feed; no earlier days. Not seen with real data.
  Drawing speed was not measured: the browser pane was hidden.
Blockers: The owner's Upstox token, and an open market (Monday 28 December).
Next Task: The first real session, then phase 3 (recording), then past days in the heatmap.
```

## 2026-12-26 — The owner's watch list

```text
Phase: 2 Order book and DOM
Task ID: IOF-034 (COMPLETED)
Status: Built and in the app. Checked with the simulated market; Upstox's public contract files
  were read for real, without a token.
Summary: Tab Watch list: any F&O name (NSE and BSE), this or next month's future, strikes around
  the money, 1 to 3 expiries, order, contract count against the limit. Stored for each owner.
  A saved list restarts that owner's running feed. The simulated market now plays any name.
Decision: Saving restarts the feed instead of changing it in place: a new name needs the contract
  file read again. When recording exists (phase 3), a change in market hours leaves a marked gap.
Files Created: migrations/versions/0030_india_orderflow_watch.py, india_orderflow/watchlist.py,
  tests/test_india_orderflow_watchlist.py, frontend IndiaWatchTab.tsx (and test)
Files Modified: db/models.py, india_orderflow/{instruments,service}.py, providers/mock.py,
  api/india_orderflow.py; frontend IndiaFlowPanel.tsx, indiaOrderflow.ts (api and lib), nav.ts,
  styles.css and their tests; documents
Tests Executed: Full backend suite, ruff, mypy; the India tests on Python 3.11; full frontend
  suite, eslint, tsc, build; the migration up, down and up on a throwaway Postgres; a walk.
Tests Passed: Backend 2,230 (7 skipped). Frontend 1,394.
Tests Failed: None.
Known Limitations: At most 20 contracts together (INDIAN_ORDERFLOW_MAX_INSTRUMENTS). Contracts at
  strikes the price has left stay on the feed until the next day or restart, within that limit.
Blockers: The owner's Upstox token, and an open market (Monday 28 December).
Next Task: The first real session. Phase 3 (recording) needs its measured rates.
```

## 2026-12-26 — Phase 2, order book and price ladder

```text
Phase: 2 Order book and DOM
Task ID: IOF-011, 012 (COMPLETED); IOF-034 (new, TODO)
Status: Built and in the app. Checked with simulated markets, not with Upstox.
Summary: A live price ladder for every contract on the feed: visible bids and asks, running
  totals, best and last price, spread, middle, microprice, balance, trading figures; lots or
  quantity, row size, text size, pause, scrolling and finding the price again; stale, partial,
  broken and closed states. One route and one owner-only live connection.
Decision: The Indian live connection uses the gold connection's code (sign-in, limits), with an
  owner-only check added, instead of a second copy. A quiet book is shown with a warning; a
  broken one is not shown.
Files Created: backend/app/india_orderflow/{dom,stream}.py, backend/app/api/india_orderflow_ws.py,
  backend/tests/test_india_orderflow_dom.py, frontend IndiaDomTab.tsx (and test),
  docs 04-orderbook-engine.md, 06-dom-engine.md, 13-api-contract.md
Files Modified: india_orderflow/{service,collector}.py, providers/mock.py,
  api/{india_orderflow,orderflow_ws}.py, main.py; frontend IndiaFlowPanel.tsx, indiaOrderflow.ts
  (api and lib), orderflowSocket.ts, nav.ts, AppShell.tsx, styles.css, vite.config.ts, nginx.conf
  and their tests; documents
Tests Executed: Full backend suite, ruff, mypy, the new tests on Python 3.11; full frontend suite,
  eslint, tsc, build; the nginx file checked with nginx itself; a walk in the browser.
Tests Passed: Backend 2,212 (7 skipped). Frontend 1,388.
Tests Failed: None.
Known Limitations: No real Upstox book has been seen. Frame rate could not be measured, because
  the browser pane was in the background. The nginx file was not tried in a running container.
Blockers: (1) The owner's Upstox analytics token. (2) Market closed until Monday 28 December.
Next Task: The first real session. Phase 3 (recording) needs its measured rates.
```

## 2026-12-26 — Phase 1, connected to the app

```text
Phase: 1 Upstox connection
Task ID: IOF-009 (COMPLETED); IOF-004 (BLOCKED: token only); IOF-006, 007 (TESTING)
Status: Connected and running. Checked with the simulated market, not with Upstox.
Summary: Upstox under Settings > Connections, a start and stop switch that survives a restart, the
  Feed health tab under India, gold under Forex only, a simulated Indian market, four owner-only
  routes, and the contracts chosen again every day at 08:00 IST.
Decision: D150. The module is on by default (the plan said off), because nothing connects before Start.
Found and fixed on the way: (1) With two brokers, Flattrade would not have loaded when Upstox was
  imported first. (2) Upstox could have been set live, which would have switched Flattrade off.
  (3) The screen called the wrong address; seen in the browser walk, now covered by a test.
Files Created: backend/app/india_orderflow/{service,preference}.py, providers/mock.py,
  backend/app/api/india_orderflow.py, backend/tests/test_india_orderflow_api.py,
  frontend/src/api/indiaOrderflow.ts (and test), frontend/src/lib/indiaOrderflow.ts,
  frontend/src/components/india-orderflow/IndiaFlowPanel.tsx (and test)
Files Modified: backend main.py, core/config.py, brokers/{registry,service}.py, tests/conftest.py,
  tests/test_broker_framework.py, .env.example; frontend nav.ts, AppShell.tsx, Connections.tsx,
  connections.ts, brokerSession.ts and their tests; documents
Tests Executed: Full backend suite, ruff, mypy, the new tests on Python 3.11; full frontend suite,
  eslint, tsc, build; a walk in the browser with a server restart while the feed ran.
Tests Passed: Backend 2,156 (7 skipped). Frontend 1,365.
Tests Failed: 1 once, src/components/mt5/Mt5ChartWorkspace.test.tsx, while other checks ran at the
  same time. It passed three times alone and in the next full run.
Known Limitations: As in the entry below: no real Upstox message has been read. The watch list is
  fixed (NIFTY and BANKNIFTY).
Blockers: (1) The owner's Upstox analytics token. (2) Market closed until Monday 28 December.
Next Task: The first real session, then fill 09-feed-capability-validation.md. Phase 2 (DOM) can
  be built meanwhile on the simulated market.
```

## 2026-12-25 — Phase 1, everything that needs no token

```text
Phase: 1 Upstox connection
Task ID: IOF-003, 005, 008, 010 (COMPLETED); IOF-006, 007 (TESTING); IOF-009 (IN_PROGRESS);
  IOF-004, 022 (BLOCKED)
Status: Built and tested as new files. Not connected to the app: no route, screen or setting.
Summary: Provider contract for free and paid feeds, normalised events with quality labels, a
  contract finder with our own ids, a reader for Upstox's binary messages, the Upstox provider,
  a book for any depth (pictures or changes), a collector with reconnects and feed health, the
  feed check, and the Upstox entry for the Connections screen.
Decision: No protobuf package. A small reader of our own reads only the fields we use, so the
  shared dependency file did not have to change.
Files Created: backend/app/india_orderflow/ (__init__, events, instruments, book, collector,
  validation, providers/{__init__,base,upstox,upstox_wire}.py), backend/app/brokers/upstox.py,
  backend/tests/india_feed_kit.py, backend/tests/test_india_orderflow_{wire,instruments,book,
  upstox,collector}.py, backend/tests/fixtures/india_orderflow/upstox_wire.json
Files Modified: Only pages in docs/indian-orderflow/ and one row in docs/BOARD.md
Tests Executed: 97 new tests, on Python 3.14 and on 3.11 (the server's version). Full backend
  suite in four parts, ruff, mypy. Upstox's real public contract file was read once.
Tests Passed: 97 new. Full suite: 2,106 passed, 7 skipped.
Tests Failed: 1 in the full run, tests/test_ai.py (provider list). It came from files the gold
  session was editing at that moment and passed when run again.
Known Limitations: No real Upstox message has been read. The mode name (full or full_d5), whether
  each update holds the whole book, the update rate and the analytics token are untested.
Blockers: (1) The owner's Upstox analytics token. (2) Market closed until Monday 28 December.
  (3) main.py, config.py, .env.example and nav.ts are in use by the gold session.
Next Task: Connect it to the app: registry line, settings, routes, Feed health tab. Then the
  first real session.
```

## 2026-12-25 — Phase 0, free and paid providers

```text
Phase: 0 Repository audit
Task ID: IOF-002 (IN_REVIEW)
Status: Plan extended. No code changed.
Summary: The owner asked that the plan hold for a paid feed later. Added the market data
  contract: capabilities with a proof state, two book modes, any depth, trades with or without
  a side, several connections, our own contract id, and simulated providers of every shape.
Files Created: docs/indian-orderflow/03-market-data-contract.md
Files Modified: 01-architecture.md, BACKLOG.md, README.md, PROGRESS.md
Tests Executed: None (documents only)
Tests Passed: –
Tests Failed: –
Known Limitations: Dhan, Zerodha and other vendors were not checked; their figures are as named
  in the request. Upstox Plus's price was not found.
Blockers: As below.
Next Task: As below.
```

## 2026-12-25 — Phase 0

```text
Phase: 0 Repository audit
Task ID: IOF-001 (COMPLETED), IOF-002 (IN_REVIEW), IOF-033 (IN_PROGRESS)
Status: Documents written. No code changed.
Summary: The repository was audited. Upstox's official pages and the feed's message file were
  read on 2026-12-25. An architecture, a task list and a risk list are proposed.
Files Created: docs/indian-orderflow/README.md, 00-repository-audit.md, 01-architecture.md,
  02-upstox-integration.md, 09-feed-capability-validation.md, 17-security-and-data-rights.md,
  19-known-limitations.md, BACKLOG.md, PROGRESS.md
Files Modified: docs/BOARD.md (one row), docs/00_README.md (one row)
Tests Executed: None (documents only)
Tests Passed: –
Tests Failed: –
Known Limitations: Nothing was tested with a real Upstox token. Upstox Plus's price and the
  general Terms of Use were not read. The VPS's resources were not measured.
Blockers: (1) The owner's approval of the architecture. (2) The owner's Upstox analytics token.
  (3) Gold OrderFlow phases 10 to 13 are being built in the same folder by another session.
  (4) The market is closed until Monday 28 December 2026.
Next Task: IOF-003 and IOF-007 (provider contract, decoder) against recorded and mock messages;
  then IOF-004 with the owner's token.
```
