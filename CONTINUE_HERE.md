# CONTINUE HERE — start page for any AI tool

Read in this order: `AGENTS.md` → `docs/21_DEV_OPERATING_MODEL.md` (how we work) → `docs/00_VISION.md` (what the owner wants) → `docs/BOARD.md` (current tasks).

## 1. Current status (short)

| Area | State |
|---|---|
| M1–M6: foundation, charts, indicators, replay, strategy DSL, backtest, paper trading | Done |
| Phase 1b-a/b: futures, shorts, rollover, expiry, margin, options, Greeks, IV | Done on SYNTHETIC data |
| Phase 1b-c: NSE bhavcopy and scrip-master importers | Bhavcopy built; not yet checked on a real file. The scrip-master importer now reads the broker's real public files (D119, I-1) |
| F&O underlyings and indices from the broker's contract files (D119, `docs/19` section 6) | Done and walked on the real files: five public files (NSE index, NSE stock and BSE index derivatives; NSE and BSE index lists) are downloaded daily from 08:30 IST (and by "refresh now" on the Connections screen, owner only); table `fno_underlyings` (migration `0024`) holds 228 underlyings (6 NSE index, 4 BSE index, 218 NSE stock) and 146 indices have broker tokens, India VIX flagged not tradable. One picker everywhere an underlying is chosen. The five old names remain only as a labelled offline sample (synthetic data). Open: the file has no tick size or margin per name (documented defaults), MIDCPNIFTY's spot index is linked by a named override, NIFTYFPI has no spot, BSE stock derivatives are not imported |
| I-2 live data review fixes | I-2F built on the Mac (D128, docs/20 section 16): the 502s came from form-encoding the jData body, now sent raw; feed supervisor with a reason when idle; live chain waits on NO_PRICE_YET and shows future, PCR, max pain, OI change and quote age; history keeps broker and synthetic sources apart with paging that ends; reminder sends stored (migration 0025); session state on India screens; watchlist prices. Not walked: needs LIVE_FEED_ENABLED=true for the VPS backend, a login and market hours |
| Phase 1b-d: live paper trading on Flattrade market data (no orders) | Built and tested on a fake feed; first real login pending (board LP-01..06) |
| Broker framework (D90–D92): contract, registry, encrypted per-user connections, broker-neutral live stack, conformance kit | Done (backend); Connections screen is task B-20. Add a broker: `docs/24` |
| AI framework (D94): provider contract, encrypted key, budget and call log; idea → strategy draft; explain backtest | Done (backend), tested with a fake provider; not yet run against the real Anthropic API; UI is task B-23 |
| Users and roles (D95); signal sources: outside signals through the same risk-checked engine, with a webhook (D96) | Done (backend); UI tasks B-25 and B-22 |
| Editable, versioned charge and margin rates (D97) | Done (backend); UI is task B-21 |
| UI: Midnight design (`docs/25`), shell, shared components (UI-01..03) and every screen (B-20..B-29) | Done (frontend). Strategy import with bot analysers, parameter sweep, partial exits and option legs included; multi-leg and partial exits are backtest only |
| UX-1 approved look and app shell (D121) | Done: frontend-only fault regressions, final neutral tokens, self-hosted Urbanist/JetBrains Mono, India/Forex top navigation, consolidated Settings, approvals tray and one-banner priority. Lint/types/build pass; 98 Vitest files / 1034 tests. Screenshot-free desktop/390 px walk and every legacy mapping in `docs/30` section 7. Contract-files GET route still returns 404 on the running server; no backend change. Light is not yet designed; private canvas access is excluded. |
| C-1 one chart engine and workspace (D122, folds in UX-2) | Built on the Mac, frontend only: one chart engine (`ChartPanel`) and one workspace (`components/chart/ChartWorkspace.tsx`) for India, MT5 and the Forex sample, with toolbar, hideable rail tabs, collapsible dock tabs, layouts 1/2/4, full screen (button or F), theme-following chart and the five speed fixes. `fx/FxChart.tsx` and `ChartContextRail.tsx` are deleted. 102 Vitest files / 1063 tests; lint/types/build pass. **Not walked:** no browser was opened; the read-only VPS walk is next (`docs/30` section 8). |
| UX-3 messages (D123) | Done, frontend only: one full-width banner per screen (the shell's); other state is an inline note (`ui/InlineNote`), a badge or a toast; screen help behind a "?" (`ui/HelpTip`). C-1 was also checked in a browser on the Mac (layout 78% x 64-65% at 1440 x 900, 390 px OK) and six layout faults fixed (`docs/30` sections 8 and 9). Local UI work: Docker stack for db/backend plus `API_PROXY=http://localhost:8000` Vite on Node 22. |
| UX-4 tokens and density (D124) | Done, frontend only: phone header 157 px (was about 300), breakpoints 768/1280/1600 only, one type/spacing/radius scale, unused rules removed; 30 screens swept at three widths (`docs/30` section 10). |
| UX-5 forms (D125) | Done, frontend only: new bot and new deployment are step forms with a review (`ui/StepForm`); the MT5 ticket keeps the stop loss in view and collapses take profit and stop entry; wide tables show six columns with a chooser (`DataTable` `optional` / `pinned`). UX plan in docs/30 section 4 complete; next UI work: UX-1b Home (needs a summary route) or the VPS walk for C-1. |
| UX-1b Home (D126) | Done: Home is the first pill and landing screen of each market (`components/HomeScreen.tsx`) over a read-only `GET /api/v1/home` route (`backend/app/home`): a sentence, four tiles, a 30-day curve from stored facts, deployments or bots, approvals waiting (Forex), the watch list. Forex with a live bridge still to walk on the VPS |
| UX-6 sign-in and market messages (D127) | Done: a reload stays signed in for 7 days of no use (httpOnly session cookie on `/api/v1/auth`, renewed quietly; Sign out and a password change end it; new setting `SESSION_TTL_DAYS`). The shell's error line and the approvals bell now belong to one market each |
| Trailing stop, time exit (DSL 1.3), per-trade loss limit, manual-signals template (D99–D101) | Done (backend). Multi-leg options and partial exits deferred |
| Market status route and owner-entered holiday calendar (D102) | Holiday calendar still empty: the owner must enter the NSE list |
| Weekend build 28–29 Nov | Track B (frontend) finished 28 Nov; A-11 (compare) and the Forex sweep form done 29 Nov: `docs/22_WEEKEND_TRACKS.md` |
| Forex through the MT5 bridge (D112 to D118; `docs/29`) | Step 0 (connection test) verified on a JustMarkets demo account. Step 1 (read-only broker data) is built in the backend, the bridge and the frontend (Forex → Markets, chart workspace, account panel; D114) and walked on the demo terminal. A connection belongs to one account. Step 2 (orders by hand on the demo account: market, limit, stop, modify, part close, close, close all, cancel; per-connection risk settings and a kill switch; `docs/29` section 12, D115) is built and walked on the demo account. Orders are off unless the server has `MT5_ORDERS_ENABLED=true` and the bridge has `InpAllowTrading` on, and only a demo account takes them. Not walked on the terminal: pending-order changes, expiry, the unknown path, the bridge's own refusals. Step 3 (strategy bots on the demo account, several at once, in approval or auto mode; `docs/29` section 13, D116) is built and walked on the demo account: bots run saved strategy versions on closed bars only, make one decision per bar, send every order through the same order function with the same checks, manage only the positions they opened, and are off unless the server also has `MT5_BOTS_ENABLED=true`. Not verified on the terminal: a late bar, a gap, a netting account, the bot limits, the History tab row by row. Trendline Breaker (D117, `docs/29` section 14) is built and walked on the demo account: a built-in signal model with a chart overlay, a three-way report on stored broker bars (indicator-style, market at the close, limit at the line) and a bot; the 5 / 20 bot made no signal in 2 h 17 min, a swing-2 bot made two trades; the pivot tie rule and the bid feed are not checked against TradingView. Review fixes for steps 1 to 3 (D118, `docs/29` section 15, bridge 0.4.1) are built and walked: conditional order status changes, re-gated delivery, kill switch and stop cancel queued entries, tick-age and expiry margins, hardened bridge. Backtests on broker symbols are built (W-6, D130, `docs/29` section 11.4); their live walk is still owed. Step 4 (tools) not started |
| Chart and market screens (C-2 to C-5, D131 to D134; `docs/16` sections 7 to 10) | Built on the Mac: every timeframe and chart type, heatmap and volume profile, market depth, tick recorder and order flow. Owed by the owner: a real NSE end-of-day file import, and depth and recording on the real feed in market hours |

- Paper only. The live runner is off (`LIVE_RUNNER_ENABLED=false`) until the owner's real checks pass.
- Data is SYNTHETIC unless a series says REAL. Cost and margin rates are placeholders to review.
- UI design: `docs/25_UI_DESIGN.md`; design canvas (private to the owner): https://claude.ai/artifact/RnPUTSDsHx4JiUMD4yTcKS
- Full round-by-round history: `docs/HISTORY.md`. Decisions: `docs/11_DECISION_LOG.md`.

## 2. How to run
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

One-line checks: `make check` (backend lint, types, tests; frontend lint, tests, build). See `docs/23_MAINTENANCE.md`.

## 3. Rules every tool keeps
Decimal/NUMERIC money only · UTC storage + IST context · data providers = swappable adapters ·
no look-ahead in any compute · versioned immutable strategy DSL (later) · risk engine authoritative ·
paper/live never mixed · keep `docker compose up` working · commit with conventional messages.

Hard safety rules: never read or print `.env`; never set `LIVE_RUNNER_ENABLED=true`; never call a broker or place an order; never edit an old migration; never mix SYNTHETIC and REAL data.

## 4. What comes next
See `docs/BOARD.md` for tasks and `docs/02_ROADMAP.md` for phases: live paper run (1b-d) → real data in backtests → AI assistant → Forex simulation → gated real-money live (needs SEBI and broker review).
