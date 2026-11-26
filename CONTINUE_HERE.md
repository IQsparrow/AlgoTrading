# CONTINUE HERE — Handoff for any AI tool (Cursor / Copilot / Claude Code)

You can finish this project in **any** AI coding tool. The agent + full plan travel with the repo.

## 1. First, make the AI read the agent
- **Cursor:** opens `.cursor/rules/algo-platform.mdc` automatically → it points to `AGENTS.md`.
- **GitHub Copilot (VS Code):** reads `.github/copilot-instructions.md` → points to `AGENTS.md`.
- **Claude Code:** reads `CLAUDE.md` + `AGENTS.md`.
- All of them: **the source of truth is `AGENTS.md` + the `docs/` folder.**

👉 Good first message to the new tool:
> "Read `AGENTS.md` and `docs/00_README.md`, `docs/02_ROADMAP.md`. Milestone 1 is done. Implement **Milestone 2 (Market Data + Charts)** per `docs/02_ROADMAP.md` and `docs/16_CHART_INTERACTION_AND_REPLAY.md`. Keep Decimal money, UTC/IST, swappable data adapters, and add tests."

## 2. Current status
- ✅ **Milestone 0 (Planning):** `docs/00`–`docs/17` complete.
- ✅ **Milestone 1 (Foundation):** backend (core/db/auth/health), Docker Compose, seed/backup, frontend skeleton, CI — **11 tests passing**.
- ✅ **Milestone 2 (Market Data + Charts), backend:** instruments API, `candles` table, `CSVAdapter` + `POST /data/ingest`, quality flags, `GET /candles` (76 backend tests green).
- 🟡 **Milestone 2, data:** full NSE instrument universe imported (2,429 instruments); synthetic series auto-provisioned for every timeframe (1m–1d); live polling endpoint `GET /live/candles`. Real intraday data is unavailable while Yahoo returns HTTP 429; data is labelled SYNTHETIC.
- ✅ **Milestone 2, frontend:** TradingView-style screen (`TradingScreen`, `ChartPanel`, `Watchlist`, `Toolbar`, `IngestPanel`). Typecheck, build, 19 vitest tests pass. Browser-verified: NIFTY 50 on 1D/1m, LTP line and LTP-first legend, crosshair follows pointer (Normal mode), go-to-date (1m and 1D anchoring), timeframe switch keeps anchor, earlier-history loading (1m 500→1000 bars), search and IDX/EQ/ALL chips, watchlist top row not clipped, live poll every 3s (`/live/candles`).
- ℹ️ **Ingest:** `POST /api/v1/data/ingest` returns 200 and job status; CSV source fails with "no CSV data" until real CSV files are added (Yahoo blocked). Frontend timeframe values are lowercase (`1m`…`1d`).
- ℹ️ **Known limit:** live tick updates can only be observed during market hours (IST 09:15–15:30); the market was closed during verification, so "as of" did not change.
- ✅ **Milestone 3 (Indicators + Bar Replay):** backend `GET /api/v1/indicators` (EMA, SMA, RSI, MACD, ATR, VWAP; `to` cutoff; 105 backend tests green). Frontend: EMA 20 / SMA 50 / VWAP overlays on the price pane, RSI / MACD / ATR oscillator pane, replay (start at an IST date, step forward/back, play/pause, exit). Typecheck, build, and 34 vitest tests pass. Browser-verified: overlays and each pane render with no 4xx; replay start, forward, back, play, pause, and exit work and never reveal bars after the cursor. Replay pauses the live poll.
- ✅ **M3 gaps closed:** replay speed (0.25x–10x, D32) and higher-timeframe overlays on a lower-timeframe chart (D30/D31, completed bars only, labelled `EMA 20 1d`). Typecheck, build, and 40 vitest tests pass. Browser-verified: overlay timeframe selector lists only higher timeframes; 1d EMA requested with `timeframe=1d`; speed selector and 5x playback confirmed.
- ℹ️ **M3 caveats:** data is SYNTHETIC, and per-timeframe series are not aggregated from each other. Live tick check is unverified while the market is closed. ESLint was not run.
- ⚠️ **Backend gotcha:** after backend code changes, run `docker compose -f infra/docker-compose.yml restart backend`. The bind-mounted uvicorn reload did not pick up the new router on macOS, and the endpoint returned 404 until restart.
- ✅ **Milestone 4 (Strategy studio + DSL + replay markers):** backend `strategies` API (create, list, validate with path-addressed 422 errors, save immutable versions, signals at cursor), long-only bar-close engine, EMA 9/21 + RSI 14 template; 145 backend tests green. Frontend: Strategy Studio (template fields, DSL JSON editor, validate, save version, React Flow read-only graph) and chart markers (ENTER/EXIT) from a strategy version. 49 vitest tests, typecheck and build pass. Browser-verified: create strategy, invalid DSL shows 2 path-addressed issues and Save version is blocked ("Not saved"), valid template saves as v1; Markers picker and Version picker work; replay markers render ENTER/EXIT up to the cursor only; timeframe-mismatch hint shows on 1D.
- ℹ️ **M4 caveats:** data is SYNTHETIC; market was CLOSED, so live tick is unverified. Unknown-reference checks run only after the schema passes (by design). ESLint was not run. Pytest warnings are pre-existing. Decisions D33–D37 in `docs/11_DECISION_LOG.md`.
- ✅ **Milestone 5 (Backtesting):** backend `backtests` API (run, list, detail, trades, metrics, report; owner-scoped), long-only bar-by-bar simulator with MIS square-off, Indian intraday cost model `in_equity_intraday_v1` (itemized), metrics per `docs/18_ANALYTICS_DEFINITIONS.md`, migration `0003_backtests_m5`. Frontend: Backtest panel in Strategy Studio (version and instrument pickers, IST date range, metric cards, equity curve, itemized costs, trades, "Re-run and compare"). 181 backend tests and 63 vitest tests pass; typecheck and build pass. Browser-verified on 20MICRONS (15m, 2026-11-11 to 2026-11-14 IST): one trade, costs itemized (gross 20.30, costs 10.34, net 9.96), rerun reports an identical result hash, and a reversed date range is rejected in the UI. Decisions D38–D44 in `docs/11_DECISION_LOG.md`.
- ℹ️ **M5 caveats:** data is SYNTHETIC. Cost rates are approximate and must be reviewed. The Sharpe-like ratio is not meaningful with one trade. The 1d refusal and GAP refusal are covered by API tests, not in the UI. The instrument picker is capped at 200 entries and omits some symbols such as NIFTY 50 (D44, open). No background worker; runs are synchronous. `account_id` deferred to M6. ESLint was not run. One pytest warning has not been examined. Exposure was corrected after browser verification (D42).
- ✅ **Milestone 6 (Paper trading), backend + frontend:** paper accounts (ADJUST-funded cash ledger), deployments of a strategy version on an instrument with manual step (`POST /paper/deployments/{id}/step`), pure incremental engine with parity to the backtest simulator, pre-trade risk checks (SIZING, KILL_SWITCH, MAX_OPEN_POSITIONS), kill switch (entries blocked, exits run), reconciliation (D48), append-only ledger, orders/executions/risk events. Migration `0004_paper_m6`. Backend 208 tests passing; frontend 76 vitest tests, typecheck and build pass. Browser-verified on 20MICRONS (15m, Verify EMA RSI v1): a new funded account stepped from 2026-11-12 produced 7 FILLED orders (4 round trips), cash matches executions, reconciliation OK; a new account with the kill switch on from 2026-11-11 produced 5 KILL_SWITCH blocks with 0 fills and an INFO event; state (cash, orders, open position, cursor) persists after page reload.
- 🔧 **M6 fix made during verification:** `backend/scripts/seed.py` created "Paper 1" with capital but no ADJUST ledger row, so cash read 0 and every entry was SIZING-rejected. The seed now funds through `create_account`, and a startup backfill posts the opening ADJUST for any account with an empty ledger. `account_view` now quantizes capital, cash, and realized P&L.
- ℹ️ **M6 caveats:** data is SYNTHETIC. Stepping is manual (no worker). The kill-switch-with-open-position "exits still run" rule is covered by an engine test, not in the browser (no bars were left to exit on). The last step summary is client-side and blank after a reload. Ledger balance columns show 6 decimals while cash cards show 2. Account-level daily loss and per-trade loss limits are not enforced (D49). Manual orders, cancel, replay-practice orders, WebSocket, global kill switch, and partial exits are deferred. The instrument picker cap (D44) is still open. ESLint was not run. Changes are not committed.
- ✅ **Phase 1b-a (futures, shorts, expiry, margin, F&O costs):** synthetic contracts only (D53). Migration `0005_fno_1b`. Backend 232 tests passing. Frontend 77 vitest tests and `npm run build` pass. DSL 1.1 shorts; v1.0 stays long-only. Continuous futures use a prefix-consistent offset, not classic back-adjustment (D57). Equity path stays MIS and notional. F&O uses `in_fno_v1` and `in_fno_margin_v1`. Search picker replaces the 200-row dropdown (D44).
- ℹ️ **1b-a caveats (honest):** data is SYNTHETIC. Rates are placeholders (`RATES_TO_REVIEW`, `rates_as_of` 2026-11-25), not an official NSE schedule. 1-minute history is about 10 sessions, so a continuous minute backtest is short. Classic back-adjustment is not implemented (D57: prefix-consistent offset). Daily MTM settlement is not implemented. Mark-to-market of a contract position that has no deployment on that contract falls back to average price. ESLint was not run. `ruff check .` was already failing on pre-existing line length and `Depends()` defaults; that was not cleaned up. The new F&O screens were not walked in the browser. Changes are not committed.
- ✅ **Phase 1b-b (options: chain, ATM selector, Black-Scholes, settlement, option margin):** synthetic only. DSL 1.2. `GET /api/v1/fno/chain`. No new migration; the chain is computed, not stored. Backend 263 tests passing. Decisions D58 and D59 (gap closures: ATR refused on options, cost model 422 instead of silent upgrade, alias module, IV labelled assumed, expiry clamp, no-look-ahead test). Frontend `costModelFor` tests added.
- ℹ️ **1b-b caveats (honest):** data is SYNTHETIC. Premiums use the synthetic underlying walk. IV on the chain is the assumed placeholder vol (NIFTY 0.15, BANKNIFTY 0.18, default 0.20), not a solved market IV. Rates and dividend yield are placeholders (`RATES_TO_REVIEW`). ATM delta at t=0 is 0.5 by convention. Short option margin is premium plus a percent of underlying notional; premium is reserved, not credited. This is not SPAN. Theta uses calendar days / 365; intraday time is not modelled. ATR and points stops are refused on option strategies (not rescaled). The cost model is not upgraded silently; mismatches return 422. The positive `in_fno_v1` option API run is not covered by a new API test. `test_option_selection.py` has a no-op `shifted` variable, so that fill test is weaker than it looks. ESLint is not configured (needs approval to add config and devDependencies). Browser walks of the F&O screens were not done. Ruff was red on pre-existing issues; resolved in `6314ad1`. CI `ruff check .` is green since `6314ad1`. Compose `alembic upgrade head || true` hides migration failures. No git history yet; 1b-a and 1b-b are not cleanly separable.
- ✅ **Pre-1b-c hardening (committed):** option fill look-ahead test made non-vacuous (`0f321da`); positive `in_fno_v1` options API test (`d18fdcc`); backend startup fails when migration fails, `|| true` removed from compose (`4a1908f`); ESLint flat config and `npm run lint` step in CI (`6524e1c`); repo-wide ruff clean with no behaviour change (`d99a14d`); lot-size gaps refused as 422 instead of 500 (`89f0842`). Backend 266 tests passing.
- 🟡 **Browser walks (Phase 1b), first round, before the D60 fix (see the post-D60 round below):**
  - (b) Short, DSL 1.1, RELIANCE EQ, 5m, MIS, 2026-11-20..25: 25 trades, all SELL, all intraday. Sign check: trade 1 entry 966.55, exit 969.75, qty 10, gross −32.00 (correct for a short that rose). Cost model `in_equity_intraday_v1`. Net P&L −191.22. **Passed for equity MIS.** Not run on FUT (see blocker).
  - (c) Expiry forced exit, DSL 1.2, ATM-2 CE on NIFTY 50, CURRENT_WEEK, 2026-11-16..25: one position held from 16 Nov 10:05 at 117.15 closed on 19 Nov 15:25 with reason `EXPIRY` at 112.30, gross −242.50, net −299.58. **Passed.** Entries are blocked on the day before expiry (`no_entry_days_before_expiry`), so 18 Nov and 19 Nov show no new trades (121 skipped in the ATM run, 0 in this one).
  - (d) ATM CE backtest, NIFTY 50 IDX, DSL 1.2, in_fno_v1, 2026-11-16..25: 43 trades, net P&L −2,798.81, costs 2,071.31, shows the in_fno_v1 cost label and the rates-to-review caveat. The API `GET /api/v1/fno/chain` returns `iv_source: "assumed"` and `rates_status: RATES_TO_REVIEW`. **Passed on the backend. Note:** superseded; the UI shows `iv_source` since `12db253`.
  - (a) Superseded by the post-D60 round below. It was blocked by D60, which is now fixed.
  - (e) Superseded by the post-D60 round below.
- ✅ **D60 decided:** option 1, scoped to synthetic data. Implemented in `48baf59` (see the post-D60 round below).
- ℹ️ **Walk caveats:** all data is SYNTHETIC. NIFTY 50 spot is about 955 in synthetic data, not the real index level, so premiums and P&L are not market-realistic. Premiums use Black-Scholes on the synthetic walk. IV is assumed (NIFTY 0.15). Rates are placeholders. Percent stops on options fire at zero premium on expiry morning (seen on 19 Nov 09:15 for ATM). ITM (ATM-2) is needed to hold into expiry. The UI shows `iv_source` since `12db253`.
- **Post-D60 round (2026-11-26; HEAD `6314ad1` or later):**
  - D60 fixed automatically in `48baf59`. Migration `0006_lot_source_d60` removes legacy lowercase `synthetic` lot rows, rebuilds one SYNTHETIC series per underlying from 2025-12-11, and adds `CHECK source IN ('SYNTHETIC','SCRIP_MASTER')`. Regression test: `backend/tests/test_lot_source_upgrade.py`. Dev DB rehearsal: downgrade to 0005, insert a legacy row, upgrade head. Result: one SYNTHETIC row, no re-seed.
  - Fresh clone at `48baf59` under `$HOME`, with `cp .env.example .env`, project `algofresh`, remapped ports 15433/16380/18000/15173 and new volumes. `/health` 200. Migrations 0001 to 0006 applied. Seed complete. Backend `pytest -q`: 281 passed. Frontend `npm ci`, `npm run lint`, `npm run test` (81 passed), `npm run build`: all rc 0. Torn down with `down -v`, clone deleted.
  - CI frontend job runs `npm run test` before the build (`ae0f891`). `ruff check .` passes with no ignores (`6314ad1`). The earlier "ruff clean" claim was wrong; 38 findings are resolved.
  - Walk (a), continuous NIFTY FUT. Strategy `Rollover walk FUT v1` (created via API: always enter, exit `close > 1000000`, fixed qty 50, 15m), 2026-11-16 to 2026-11-25, `in_fno_v1`, capital 5,000,000. Two trades, both `ROLLOVER`: 17 Nov 09:15 gross −14,005.00 and 24 Nov 09:15 gross +19,720.00. Realized NET P&L 5,225.91. FINAL EQUITY 4,882,882.31 includes an open position marked to market at window end (D57). `Verify EMA RSI v1`, same range: 4 trades, no ROLLOVER (no position spanned an expiry), costs 3,368.06.
  - Walk (d), `ATM CE walk v1`, NIFTY 50 IDX, specific, 2026-11-16 to 2026-11-25, `in_fno_v1`: 47 trades, NET P&L −19,009.12, costs 2,616.62, FINAL EQUITY 4,980,990.88 (equals 5,000,000 − 19,009.12).
  - Walk (e), paper, continuous NIFTY 50 IDX, `Rollover walk FUT v1`, start 25 Nov. Account `Walk e FUT 2` (capital 5,000,000). First step: 25 bars, 1 fill BUY 50 at 23,435.50, MARGIN_BLOCK −117,177.50, FEE −76.08, reconciliation "Reconciled". Margin release not reached: no bars after 25 Nov 15:00. Account `Walk e FUT` (default limit) rejected 23 entries with MAX_NOTIONAL (notional about 1.17M against a 1,000,000 limit), so the risk gate works. To run the walk, `max_notional` on `Walk e FUT 2` was set to 5,000,000 by SQL on the dev DB only. No API or UI can change this value.
  - Option chain UI: deferred (D61).
  - Incidents: (1) Stale backend process. uvicorn `--reload` did not load `48baf59` on this bind mount. The old lot-insert code hit the new CHECK and returned 500 (`ck_lot_size_source`). Fixed with `docker compose restart backend`. Restart after every backend commit. (2) Stale dev DB. Pre-D60 rows needed a manual re-seed before `48baf59`. The migration now handles it. (3) `.gitignore` (`09b9d7a`): unanchored `data/` hid `backend/app/data/`. (4) `758899b` does not build alone and was not rewritten.
  - Open defects, not fixed. Decide before 1b-c:
    1. Paper equity for futures double-counts notional. `account_view` in `backend/app/paper/service.py` computes `equity = cash + Σ net_qty × mark`. Margin is already out of cash, so the 1-lot position shows EQUITY 6,054,521.42 on capital 5,000,000 (expected about 4,999,923.92).
    2. Default paper `max_notional` (1,000,000) blocks any single NIFTY futures lot. No endpoint changes it.
    3. ROLLOVER timing: observed at 09:15, two sessions before the Thursday expiries of 19 Nov and 26 Nov. The docs do not state this rule. Confirm it.
    4. Backtest labels: NET P&L is realized only; FINAL EQUITY includes an open position at its mark (D57). The UI should say so.
    5. Paper margin release was not exercised in the browser. It is covered only by `backend/tests/test_fno_reconcile.py`.
- **1b-c (real data adapters), 2026-11-26:** code and tests in place; decisions D62 to D65. Not done: a real broker provider (D54 still open), a scheduled daily job (CLI only: `python -m scripts.import_fno`), real-data option pricing, and a browser walk on real files (none exist in the workspace).
  - Verified: backend 312 tests pass (281 existing plus 31 new), ruff clean. On a throwaway Postgres database (`algo_1bc`, dropped afterwards): migrations reached 0006; the scrip master created 3 contracts and one NIFTY lot row dated 2026-11-26; the bhavcopy fixture created 4 contracts and inserted 5 daily bars; a rerun inserted 0; the lot lookup refuses 2026-11-25. Dev regression: the continuous NIFTY walk reproduces result hash `8e04d1bb...223b0c` (unchanged).
  - Behaviour to know: importing a scrip master for an underlying turns off its synthetic continuous series until real bars exist. A 15m continuous run for that underlying is refused (D63).
  - Layouts are unverified against NSE files (D62). Confirm the UDiFF column names against one real bhavcopy file before relying on imports.
  - The fixtures in `backend/tests/fixtures/fno/` are hand-built in the documented names, not NSE samples.
  - Test change: the D60 lot test now expects the one-source rule (D63).
  - No migration added; 0006 is still head (the CHECK already allowed `SCRIP_MASTER`).
  - Compose now mounts `../data/fno` at `/data/fno`. Recreate the backend (`up -d backend`), because `restart` does not apply new mounts.
- **Open defects from before 1b-c, resolved in the money and risk round below:** (1) paper futures equity double-counted notional, now fixed (D70); (2) the default `max_notional` blocked any single NIFTY lot, now margin-bounded for F&O (D66); (3) ROLLOVER timing is documented (D67); (4) NET P&L and FINAL EQUITY labels, now fixed (D68); (5) paper margin release walked in the browser (below).
- **Money and risk round (2026-11-26), code and walks:**
  - Equity: one helper for backtest and paper (`app/core/valuation.py`, D70). Walk (a) final equity moved from 4,882,882.31 to 5,000,674.56 (+117,792.25, the open position's margin). Result hash changed from `8e04d1bb...223b0c` to `b9824967...`. Trades and realized P&L (5,225.91) are unchanged.
  - Paper walk, `Margin walk`, continuous NIFTY 50 IDX, from 10 Nov, 5,000,000 capital: MARGIN_BLOCK 12 Nov 09:30 (-118,726.75), MARGIN_RELEASE 17 Nov 09:15 (+118,726.75) at the rollover, then MARGIN_BLOCK 17 Nov 09:15 (-115,592.50), MARGIN_RELEASE 24 Nov 09:15, MARGIN_BLOCK 24 Nov 09:15 (-117,792.25). Reconciliation: Reconciled. Equity card 4,985,576.16 = cash 4,867,783.91 + blocked margin 117,792.25 + unrealized 0.
  - Risk editor: the `Margin walk` open-positions limit changed from 10 to 6 in the browser, logged as `RISK_PROFILE` INFO (version 1 to 2). The first save failed validation because the backend returns six decimals; the form now shows two.
  - Daily NIFTY continuous backtest (1d, FUT NRML, 16 to 25 Nov, 5,000,000): two `ROLLOVER` trades (17 Nov and 24 Nov at 09:15), realized NET P&L 1,440.73, final equity 4,996,889.38. Result hash `3c693f32...`.
  - Tests added: equity invariants for long and short FUT, long and short EQ, a CE premium margin, simulator and paper parity on equity, and the paper account view; per-contract lots with two expiries; daily entry and expiry fills; API refusals; the risk-profile API; the notional rule for one lot.
  - Not done: option backtests with real premiums (D72, deferred). Option daily backtests stay refused.
  - Environment: the frontend container's `npm install` hung after a recreate, and the Vite proxy target `backend:8000` does not resolve from the host. For the browser walk I ran a host-only Vite on port 5174 with a temporary config (deleted after the walk). Check the container's dev server before relying on port 5173.
  - Inspector: `python -m scripts.inspect_fno_file PATH` prints the delimiter, header, first rows and the matching layout (or the missing names), without importing.
- **Next:** no real-data walk yet. Confirm the D62 layouts on one real bhavcopy file with the inspector, choose a broker (D54), and decide whether option backtests need real premiums first (D72). Decisions D52 to D72.
- ✅ **Phase 1b-d (live paper on FakeBroker, build), 2026-11-26:** research committed in `bbd09f3`; build in `1343248` (paper hooks), `e023c93` (live backend, migration 0007, API), `2b56a75` (UI); docs follow. Decisions D73 to D86 in `docs/11_DECISION_LOG.md`. D76 is approved with its values. D78 (Flattrade timestamps are IST wall clock) is an assumption until the checklist. D85 and D86 await your review. Plan, checklist, VPS note, and caveats: `docs/20_LIVE_PAPER_PLAN.md` (§7, §8, §9).
  - Built: `backend/app/live/` (Flattrade client with a market-data allowlist, WebSocket feed, quote book, minute bars, live prices and fills, runner, halts, daily master refresh, kill switch). Migration `0007_live_1bd`. API `/api/v1/broker/flattrade/*` (login-url, callback, status, logout, diagnostics) and `/api/v1/system/kill-switch`. Frontend: Connect Flattrade panel, live badge, paper-live deployments.
  - Verified (FakeBroker only; no real login, no Flattrade endpoint called, no market-hours run): fresh clone of `2b56a75` under `$HOME`. Migrations 0001 to 0007 on a clean Postgres 16; downgrade to 0006 and back to head; `/health` 200; in-container `pytest` 429 passed; `npm ci`, lint, 91 vitest tests and build all rc 0. Host: `ruff check .` rc 0, pytest 429 passed. Clone torn down with `down -v`; dev stack untouched.
  - Not done: real login, scrip master layout, encoding and time-zone checks (docs/20 section 7). Browser walk of the live panel. Market-hours run (waits for your go).
  - To apply on the dev stack when you are ready: add the `FLATTRADE_*` values to `.env` (placeholders in `.env.example`), then `docker compose -f infra/docker-compose.yml up -d backend`. The start command runs `alembic upgrade head`, which applies 0007 to the dev DB. Keep `LIVE_RUNNER_ENABLED=false` until the checklist is done.
  - Caveats: `docs/20` section 9. Not tested against the real server: the WebSocket transport. Not CI-tested: the Postgres advisory lock. npm audit: 8 findings, not addressed.


## 3. How to run (verify before continuing)
```bash
cp .env.example .env
docker compose -f infra/docker-compose.yml up --build
# backend  → http://localhost:8000/health
# frontend → http://localhost:5173
```
Backend tests:
```bash
cd backend && python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]" && pytest -q
```

## 4. Milestone 2 scope (what to build next)
Per `docs/02_ROADMAP.md` (M2) + `docs/04` + `docs/05` + `docs/16`:
1. **Instrument master API** — list/search instruments (`GET /instruments`), seed already provides samples.
2. **Candle model + ingest adapter** — `candles` table (UNIQUE instrument+timeframe+ts), a `CSVAdapter` implementing a `DataAdapter` interface (swappable), `POST /data/ingest`, data-quality flags (gaps/dupes).
3. **Candle API** — `GET /candles?instrument_id&timeframe&from&to`.
4. **Chart UI** — Lightweight Charts component with pan/zoom/crosshair/timeframe switch/go-to-date (docs/16 §1.1).
5. **Tests** — candle uniqueness, ingest validation, candle query correctness.
Acceptance: ingest ≥1 index + N equities; candles queryable by timeframe; charts render + navigate.

## 5. Rules the AI must keep (from AGENTS.md)
Decimal/NUMERIC money only · UTC storage + IST context · data providers = swappable adapters ·
no look-ahead in any compute · versioned immutable strategy DSL (later) · risk engine authoritative ·
paper/live never mixed · keep `docker compose up` working · commit with conventional messages.

## 6. Roadmap remaining
M2 (data+charts) → M3 (indicators + bar replay) → M4 (strategy studio + DSL + replay markers, done) →
M5 (backtesting, done) → M6 (paper trading, done) → Phase 1b (F&O, next) → Phase 2 (Forex, docs/17) →
Phase 3 (AI) → Phase 4 (live+SEBI) → Phase 5 (hardening).

## 7. Push to GitHub first (recommended before switching machines/tools)
```bash
git init && git add . && git commit -m "feat: planning docs, agent, and Milestone 1 foundation"
git branch -M main
git remote add origin git@github.com:<you>/dual-market-algo.git   # private repo
git push -u origin main
```
Then clone anywhere and continue with your preferred AI tool.
