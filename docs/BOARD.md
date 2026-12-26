# Task Board

One line per task. Status: Todo → Doing → Review → Done. Owner agent from `docs/21_DEV_OPERATING_MODEL.md`.
Only the docs-keeper (or the tool finishing a task) edits this file. History of finished phases stays in `CONTINUE_HERE.md`.

## Now — Phase 1b-d: live paper trading (Flattrade)

| ID | Task | Agent | Status | Commit / note |
|---|---|---|---|---|
| LP-01 | Real login through Connect Flattrade; note redirect parameter and message | Owner | Review | I-2E: owner login confirmed on 10 and 11 Dec; Connections says connected for today, expires next day 05:00 IST. Redirect parameter deliberately not inspected; docs/20 section 15 |
| I-1 | All F&O underlyings and all indices from the broker's public contract files (D119): real layout, daily refresh and "refresh now", `fno_underlyings` table (migration `0024`), underlying routes, one picker, import card | data-dev | Review | Walked on the real files: 228 underlyings, 146 indices; `docs/19` section 6 |
| I-2 | F&O review fixes, live data feed, live quotes and option chains, history paging, daily login reminder | data-dev | Fixed, walk pending | I-2F (D128, docs/20 section 16) built on the Mac: raw jData body (cause of the 502s), feed supervisor and reason, chain NO_PRICE_YET/future/OI change, history sources and paging, reminder stored (0025), subscriptions, session state, watchlist prices. Next: owner sets LIVE_FEED_ENABLED=true for the backend process, logs in, re-walk Part E steps 2-5 in market hours |
| LP-02 | Download NFO scrip master; run `inspect_fno_file`; report layout | data-dev | Done | Files are public links on the Pi docs page; layout fixed (`docs/20` section 2.5). `FLATTRADE_SCRIP_MASTER_URL_NFO` is no longer needed by the daily job |
| LP-03 | Diagnostics call: body encoding, timestamp time zone, history depth | Owner | Review | I-2E BLOCKED: Diagnostics button 422 Field required; parameterized call 502 jData is not valid json object on both days. No broker timezone/depth confirmed; cached NIFTY history has synthetic provenance. I-2F, docs/20 section 15 |
| LP-04 | Fix `layouts.py` and `app/live/clock.py` from LP-02/LP-03 results; tests | data-dev | Doing | `layouts.py` (file part) done in I-1; `app/live/clock.py` still waits for LP-03 |
| LP-05 | First market-hours run: NIFTY future + NIFTY ATM CE, 30 min | Owner + qa-reviewer | Todo | Blocked by LP-04 |
| LP-00 | Enter the NSE holiday list (System → market calendar, or `PUT /market/holidays`) from the exchange's published list | Owner | Todo | Until then every weekday counts as a trading day (D102) |
| LP-06 | Phase 1b-d close-out and tag | docs-keeper | Todo | Blocked by LP-05 |

## UX realignment - approved written look (2026-12-06)

| ID | Task | Agent | Status | Commit / note |
|---|---|---|---|---|
| UX-1 | Walkthrough fault fixes; approved tokens and self-hosted fonts; market-aware top navigation, Settings, approvals tray and one-banner priority | frontend-dev | Done | D121; 98 Vitest files / 1034 tests, lint/types/build pass. Screenshot-free desktop/390 px walk in `docs/30` section 7; contract-files server route still returns 404 (backend deployment not changed). |
| UX-1b | Home summary screen per market, with a read-only summary route | Claude (on the Mac) | Done | D126; `docs/30` section 12. 1077 frontend and 7 new backend tests; Forex with a live bridge not walked (no bridge on the Mac) |
| UX-6 | Stay signed in across reloads (session cookie); each market shows only its own shell messages and the approvals bell only on Forex | Claude (on the Mac) | Done | D127. Reload, sign out and both markets checked in a browser |
| UX-2 | Shared chart workspace layout | frontend-dev | Done (folded into C-1) | Built as part of C-1; see `docs/30` section 8 |
| C-1 | One chart engine and one chart workspace for India, MT5 and the Forex sample; speed fixes, theme-following chart, full screen | Claude (owner chose to build on the Mac) | Built; checked in a browser on the Mac; VPS walk pending | D122; frontend only. 102 Vitest files / 1063 tests, lint/types/build pass. Mac browser check 2026-12-09 found and fixed six layout faults (`docs/30` section 8). Still to walk on the VPS (layout share at 1440 x 900, 390 px, live MT5 forming bar, TLB, replay, drawings) is still to do, `docs/30` section 8 |
| UX-3 | Messages: one full-width banner per screen, panel notes, help behind "?" | Claude (owner asked Claude to build UI on the Mac) | Done | D123; `docs/30` section 9. 103 Vitest files / 1066 tests, lint/types/build pass. Toasts still per screen; Risk-limits field hints unchanged |
| UX-4 | Tokens and density: phone header, three breakpoints, type/spacing/radius scale, unused rules removed | Claude (on the Mac) | Done | D124; `docs/30` section 10. Phone header 300 -> 157 px; 30 screens clean at 1440/1024/390; 1066 tests pass |
| UX-5 | Forms: step create flows (new bot, new deployment), slimmer order ticket, table column chooser | Claude (on the Mac) | Done | D125; `docs/30` section 11. 1071 tests pass; order ticket checked in tests only (no bridge on the Mac) |
| W-6 | Forex backtests on MT5 broker symbols (profit, spread and swap by the symbol's own settings; conversion from stored bars) | mt5-dev | Review (PARTIAL: the walk with the live terminal is owed) | D130; `docs/29` section 11.4a. Checked on a scratch copy of the stored demo bars with the bridge offline; calculation-mode numbering follows MetaQuotes, not the task text |
| C-2 | Every timeframe (25m, 75m, 125m, 2H to 4H, 1W, 1M, custom, favourites), chart types (hollow, Heikin Ashi, bars, line, area, baseline) and log/percent scales | Claude (on the Mac) | Done | D131; spec `docs/16` section 7 |
| C-3 | Market heatmap and movers from the NSE bhavcopy (live quotes in market hours), volume profile on the chart | Claude (on the Mac) | Built; first import of a real NSE file pending (owner) | D132; spec `docs/16` section 8. |
| C-4 | Market depth: five best bids and asks from the Flattrade feed, on Markets > Depth and flow | Claude (on the Mac) | Built; check on the real feed in market hours pending (owner session) | D133; spec `docs/16` section 9 |
| C-5 | Tick recorder and order flow (delta bars, footprint, day profile, tape) from prints the app records | Claude (on the Mac) | Built; first recorded session pending (owner: `LIVE_FEED_ENABLED=true`, log in, start a recording) | D134, D136 (prints kept 30 days); spec `docs/16` section 10 |
| C-6 | Drawing tool rail: lines, Fibonacci, patterns, Long and Short position, brush, text, symbols, measure, zoom | Claude (on the Mac) | Done | D135; spec `docs/16` section 11; walked on the Indian chart, rail checked on the Forex chart |
| C-7 | More drawing tools (info line, angle, cross, arrow, pitchfork, Fibonacci fan and time zones, Gann fan, ranges, highlighter, circle, ellipse, triangle, path, callout, price label), style bar, undo and redo, stay in drawing mode, one-column rail; Indian screens re-checked at 390 and 1440 px | Claude (on the Mac) | Review | D156; spec `docs/16` section 12; screenshots `docs/ui-audit/2026-12-26-chart-tools/`; walked on the Indian chart with sample data |
| SB-1 | Option premium breakout (rule document 1.8) in the engine, backtest, form and report; guided strategy builder for stocks, futures, options, spreads and Forex | Claude (on the Mac) | Review | D157; spec `docs/06` section 8; every builder choice saved and backtested on the sample copy; not run on real premiums; paper trading refuses it for now |
| SB-2 | Forex screens offer Forex only: builder, form, strategy lists, templates and backtest picker; the India side leaves Forex out | Claude (on the Mac) | Review | D158 |
| OF | OrderFlow for gold: phases 0 to 13 (documents, live book, quality log, delta and CVD for ten bar lengths, large trades, live heatmap, footprint, price ladder, recording and data health, replay, volume profile and VWAP, liquidity walls, price gaps and structure, strategy rules on order flow, AI analyst, paper trading and backtests in USDT, load measures, backup) | Claude (on the Mac) | Doing | D139 to D149 and D151; tasks and results in `docs/orderflow/TASK_TRACKER.md`. The long run OF-204 ends 29 December; a first full day is being recorded; the AI analyst waits for a first real answer (needs the owner's AI key); the VPS part of phase 13 (reboot walk, OF-1302) waits for the owner's server (OF-103), and a week of server samples is running; the owner should check the fee on their own exchange account |
| IOF | Indian market OrderFlow on the free Upstox feed (paid feeds later): phases 0 to 2 | Claude | In progress | Phase 0 approved. Phase 1 built and connected (D150): Upstox under Connections, start and stop, Feed health tab under India, a simulated market. Phase 2 built: the live price ladder (DOM) and the owner's watch list. Live heatmap built from memory (phase 4, before the recording). Waits for the owner's Upstox analytics token and one real market session (28 December at the earliest). `docs/indian-orderflow/PROGRESS.md` |

## Weekend build (28–29 Nov) — see `docs/22_WEEKEND_TRACKS.md`

Track B (frontend) is done: UI-00 to UI-03d, B-01 to B-08, B-20 to B-29, B-27b (Telegram account login) and MT5-01 (MT5 connections screen); last commit `cb123fe`. A-11 (backtest compare tab) and the Forex sweep form are also done. Not built: MT5 step 4 (docs/29 section 4). MT5 step 0 is verified on the owner's JustMarkets demo account (2026-12-03). MT5 step 1 (read-only broker data, `docs/29` section 10, D113): backend, migration `0020` and bridge 0.2.0 are built and checked on the demo terminal. MT5 step 1 screens (W-3, `docs/29` section 11, D114): Forex → Markets, the chart workspace (own address, indicators, drawings, replay, live lines and a forming candle marked not closed), the read-only account panel and the Forex chart and tools offering broker symbols are built and walked on the demo terminal; one M5, one H1 and one D1 bar matched the terminal exactly. One account per connection is enforced (migration `0021` holds the deals count). Backtests on broker symbols are built (W-6, D130; `docs/29` section 11.4a). MT5 step 2 (orders on a demo account, by hand; `docs/29` section 12, D115): backend, migration `0022`, bridge 0.3.0 and the screens (order ticket, account actions, orders log, risk form, kill switch) are built and were walked on the demo account (market, modify, part close, close, close all, limit, cancel and two refusals; click to result 130 to 560 ms). The server switch `MT5_ORDERS_ENABLED` and the bridge input `InpAllowTrading` are both off by default and were turned back off after the walk. Not verified: the phone layout in a real browser, modifying a pending order, order expiry, the `unknown` path and the bridge's own refusals on the terminal (stand-in tests only), and a non-demo account. MT5 step 3 (strategy bots on a demo account, several at once; `docs/29` section 13, D116, W-5): backend, migration `0023`, bridge 0.4.0 (closed bars, margin mode) and the screens (Forex → Bots, approval banner with a countdown, bot marks on the chart workspace, an MT5 tab in Strategy Studio) are built and were walked on the demo account: two M1 bots for 32 minutes (EMA cross on EURUSD.m in auto mode, RSI on XAUUSD.m in approval mode), 11 orders filled, one approval left to time out, one pause and resume, two backend restarts mid-run; the net of the stored deals (-11.20 USD) equals the change in the account balance. The switches `MT5_BOTS_ENABLED` and `MT5_ORDERS_ENABLED` and the bridge input `InpAllowTrading` are off by default and were turned back off after the walk. Not verified: the terminal's History tab row by row (only its balance), a late bar, a gap, a netting account and the bot limits on the terminal (stand-in tests only), and the phone layout on a real phone. Trendline Breaker (D117, `docs/29` section 14) is built and walked on the demo account: a built-in signal model with a chart overlay, a three-way report on stored broker bars (indicator-style, market at the close, limit at the line) and a bot; the 5 / 20 bot made no signal in 2 h 17 min, a swing-2 bot made two trades; the pivot tie rule and the bid feed are not checked against TradingView. Review fixes for steps 1 to 3 (D118, `docs/29` section 15, bridge 0.4.1) are built and walked: conditional order status changes, re-gated delivery, kill switch and stop cancel queued entries, tick-age and expiry margins, hardened bridge.
Status detail stays in `docs/22_WEEKEND_TRACKS.md`; fold it back here on Monday.

## Next — Realignment (blocked on `docs/00_VISION.md`)

| ID | Task | Agent | Status | Commit / note |
|---|---|---|---|---|
| RA-01 | Owner fills `docs/00_VISION.md` sections 1–10 | Owner | Todo | |
| RA-02 | Gap analysis: vision vs built; keep / change / drop list | Claude (planner) | Todo | Blocked by RA-01 |
| RA-03 | Revised roadmap and task list from RA-02 | Claude (planner) | Todo | Owner approves |

## Housekeeping

| ID | Task | Agent | Status | Commit / note |
|---|---|---|---|---|
| HK-01 | Private GitHub remote and first push (backup; CI runs) | Owner | Done | `main` is pushed to GitHub |
| HK-02 | Move old rounds in `CONTINUE_HERE.md` to a history section | docs-keeper | Done | `docs/HISTORY.md` |
| HK-03 | Repo clean-up and maintenance plan (`docs/23_MAINTENANCE.md`, `Makefile`) | Claude | Done | |
| HK-04 | Weekly hygiene routine (`make hygiene` + `repo-hygiene` skill) | docs-keeper | Recurring | |

## Next — baseline follow-ups (from T-00, 26 December)

| ID | Task | Agent | Status | Commit / note |
|---|---|---|---|---|
| T-00 | Baseline: snapshot, checks, record of the repository state | Claude | Done | `docs/architecture-audit/20-baseline-t00.md` |
| T-01 | Stop and the kill switches cover every path that opens a trade, including resting orders | mt5-dev + backend-dev | Review | `9f7f82b` (D152). Demo walk owed |
| T-02 | Database backup and restore proven on a copy | backend-dev | Review | `scripts/db_backup.py`; restore proven on a copy, 61 of 61 tables |
| T-03 | MT5 account type and selected account shown the same everywhere | frontend-dev | Review | One shared selection; unknown never says DEMO |
| T-04 | Unclear broker replies are reconciled before an order is closed | mt5-dev | Review | D153. Demo walk owed |
| T-05 | A data source on every bar; real instruments keep real bars only | data-dev | Todo | |
| T-06 | India paper bookkeeping: account lock, open-position value, expiry, close | backend-dev | Todo | After T-01 |
| T-07 | Silent live-feed watchdog; alerts for MT5 events | data-dev + mt5-dev | Todo | |
| T-08 | CI runs the migrations on Postgres; dependency versions locked | backend-dev | Todo | |
| T-09 | One table of what each engine supports for a strategy | backend-dev | Todo | After T-01 |
| T-10 | Simpler navigation and watchlist | frontend-dev | Todo | Owner approves the design first |
| N-10 | News events: add by hand or import a CSV/JSON file, History of corrections, News tab under Markets | Claude | Review | D154. Records only; no trading, AI or network |
| S-01 | Telegram signals to an MT5 demo bot: outside-signal bots, signal queue, `MT5_SIGNALS_ENABLED`, link a chat to a bot | Claude | Review | D155, docs/29 §17. Demo walk and a real channel owed |

## Later (not started; order decided after RA-03)
- Real option premiums in backtests (D72) · Dhan historical data adapter (D74) · VPS deployment · Phase 2 Forex · Phase 3 AI assistant · Phase 4 real-money live
