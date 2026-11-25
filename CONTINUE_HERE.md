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
- ℹ️ **1b-b caveats (honest):** data is SYNTHETIC. Premiums use the synthetic underlying walk. IV on the chain is the assumed placeholder vol (NIFTY 0.15, BANKNIFTY 0.18, default 0.20), not a solved market IV. Rates and dividend yield are placeholders (`RATES_TO_REVIEW`). ATM delta at t=0 is 0.5 by convention. Short option margin is premium plus a percent of underlying notional; premium is reserved, not credited. This is not SPAN. Theta uses calendar days / 365; intraday time is not modelled. ATR and points stops are refused on option strategies (not rescaled). The cost model is not upgraded silently; mismatches return 422. The positive `in_fno_v1` option API run is not covered by a new API test. `test_option_selection.py` has a no-op `shifted` variable, so that fill test is weaker than it looks. ESLint is not configured (needs approval to add config and devDependencies). Browser walks of the F&O screens were not done. Ruff is still red on pre-existing issues (E501, I001 in `backtest/service.py`, B008 in `api/fno.py`, UP017 in `test_option_selection.py`). CI `ruff check .` remains red. Compose `alembic upgrade head || true` hides migration failures. No git history yet; 1b-a and 1b-b are not cleanly separable.
- ✅ **Pre-1b-c hardening (committed):** option fill look-ahead test made non-vacuous (`0f321da`); positive `in_fno_v1` options API test (`d18fdcc`); backend startup fails when migration fails, `|| true` removed from compose (`4a1908f`); ESLint flat config and `npm run lint` step in CI (`6524e1c`); repo-wide ruff clean with no behaviour change (`d99a14d`); lot-size gaps refused as 422 instead of 500 (`89f0842`). Backend 266 tests passing.
- 🟡 **Browser walks (Phase 1b, data as of 2026-11-26 IST):**
  - (b) Short, DSL 1.1, RELIANCE EQ, 5m, MIS, 2026-11-20..25: 25 trades, all SELL, all intraday. Sign check: trade 1 entry 966.55, exit 969.75, qty 10, gross −32.00 (correct for a short that rose). Cost model `in_equity_intraday_v1`. Net P&L −191.22. **Passed for equity MIS.** Not run on FUT (see blocker).
  - (c) Expiry forced exit, DSL 1.2, ATM-2 CE on NIFTY 50, CURRENT_WEEK, 2026-11-16..25: one position held from 16 Nov 10:05 at 117.15 closed on 19 Nov 15:25 with reason `EXPIRY` at 112.30, gross −242.50, net −299.58. **Passed.** Entries are blocked on the day before expiry (`no_entry_days_before_expiry`), so 18 Nov and 19 Nov show no new trades (121 skipped in the ATM run, 0 in this one).
  - (d) ATM CE backtest, NIFTY 50 IDX, DSL 1.2, in_fno_v1, 2026-11-16..25: 43 trades, net P&L −2,798.81, costs 2,071.31, shows the in_fno_v1 cost label and the rates-to-review caveat. The API `GET /api/v1/fno/chain` returns `iv_source: "assumed"` and `rates_status: RATES_TO_REVIEW`. **Passed on the backend. Note:** the UI does not display `iv_source`; the label is API-only.
  - (a) Continuous FUT with rollover: **blocked.** `instrument_lot_sizes` starts 2026-11-26, after the last synthetic completed session (2026-11-25). No FUT trade date has a lot size, so the run returns 422 ("lot size history for NIFTY starts later than this window"). No rollover observed.
  - (e) Paper deployment on a future: **not run.** Expected to hit the same gap. The paper path (`paper/service.py`, `lot_on`) is not wrapped in the refusal and could return a 500 for dates before the lot rows. Not fixed.
- ⚠️ **Open decision (D60, proposed):** choose how to unblock FUT walks and paper on futures: (1) backfill lot-size history with placeholder rows earlier than 2026-11-26, with a logged decision; (2) wait for synthetic sessions on or after 2026-11-26; (3) accept as a caveat and skip FUT walks.
- ℹ️ **Walk caveats:** all data is SYNTHETIC. NIFTY 50 spot is about 955 in synthetic data, not the real index level, so premiums and P&L are not market-realistic. Premiums use Black-Scholes on the synthetic walk. IV is assumed (NIFTY 0.15). Rates are placeholders. Percent stops on options fire at zero premium on expiry morning (seen on 19 Nov 09:15 for ATM). ITM (ATM-2) is needed to hold into expiry. The UI does not show `iv_source`.
- ⏭️ **Next:** stop and wait for the D60 decision and approval to continue. Do not start 1b-c (no bhavcopy adapter, no broker adapter). Brief remains `docs/19_PHASE1B_FNO_PLAN.md`. Decisions D52–D60.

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
