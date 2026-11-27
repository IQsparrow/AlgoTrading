# 22 — Weekend build: two tracks (28–29 Nov 2026)

Two tools build at the same time on `main` in the same folder. To avoid clashes the work is split by folder.

| Track | Tool | May edit | Must not edit |
|---|---|---|---|
| **A — Framework and backend** | Claude | `backend/**`, `infra/**`, `docs/**`, `.env.example` | `frontend/**` |
| **B — UI** | GitHub Copilot | `frontend/**` only | `backend/**`, `infra/**`, `docs/**`, `.env*`, migrations |

## Rules for both tracks

- **Commit only your own files:** `git add frontend/<paths>` (Track B) — never `git add -A`, `git add .` or `git commit -a`. The other tool has unfinished files in the same folder.
- Never `git stash`, `git reset`, `git checkout -- <file>`, `git clean` or switch branches. If `git status` shows files you did not change, leave them alone.
- Never read `.env`. Never set `LIVE_RUNNER_ENABLED=true`. Never call a broker.
- Track B needs a backend change? Stop that task, write the needed route and response shape in the report, and go to the next task.
- One task per chat. End each task with the `verify-and-report` report. Frontend checks only for Track B: `npm run lint`, `npm run test`, `npm run build`.
- Do not restart or rebuild the Docker backend (Track A does that). The frontend dev server may be restarted.

## Track B tasks (Copilot, in this order)

Agent for all: `frontend-dev`. Skill: `ui-component`. Read `docs/16_CHART_INTERACTION_AND_REPLAY.md` for chart work.

### B-01 App shell and navigation
- Goal: the app has a proper layout that scales to many screens.
- In scope: replace the row of top buttons with a left sidebar (icons + labels, collapsible) grouped as **Trade** (Trading, Option chain), **Build** (Strategy Studio, Backtests), **Run** (Paper, Daily summary), **System** (Connections, Settings). Keep the PAPER badge and backend health in a slim top bar. Remember the last view in `localStorage`. Add empty placeholder pages for **Connections** and **Settings** ("Coming soon").
- Out of scope: routing library, new backend calls.
- Acceptance: every existing screen still opens and works; view survives a reload; keyboard focus order is sensible; tests for the nav state helper.

### B-02 Mobile and small-screen layout
- Goal: usable on a phone (≥ 360 px wide) and a tablet.
- In scope: responsive CSS for the shell, Trading screen (chart full width, watchlist as a drawer), Paper, Option chain (horizontal scroll with sticky strike column), Daily summary. Sidebar becomes a bottom tab bar or a hamburger drawer under 768 px.
- Acceptance: no horizontal page scroll at 360, 768 and 1280 px; tap targets ≥ 40 px; desktop layout unchanged.

### B-03 Chart drawing tools
- Goal: draw on the chart like TradingView basics.
- In scope: horizontal price line, trend line (two points), vertical time line, rectangle; select, move, delete; a small drawing toolbar; drawings saved per instrument + timeframe in `localStorage` (versioned key) behind a small `drawingsStore` module so the storage can move to the backend later. In replay mode, a drawing is shown but never reveals bars after the cursor.
- Out of scope: Fibonacci tools, text notes, backend storage.
- Acceptance: drawings survive reload and timeframe switch back; delete works; unit tests for the store and the geometry helpers.

### B-04 Saved watchlists
- Goal: several named watchlists.
- In scope: create, rename, delete lists; add/remove/reorder instruments; choose the active list; stored in `localStorage` behind a `watchlistStore` module (same reason as B-03). Keep the existing search and the IDX/EQ/ALL chips; add FUT/OPT chips if the instruments API already supports the filter.
- Acceptance: lists survive reload; empty-list state; tests for the store.

### B-05 Multi-chart layout
- Goal: 1, 2 (side by side) or 4 (2×2) charts on the Trading screen.
- In scope: layout picker; each pane has its own instrument and timeframe; one pane is "active" (toolbar and watchlist clicks apply to it); optional "sync crosshair time" toggle; layout saved in `localStorage`. Live polling must not multiply needlessly: one poll per distinct instrument+timeframe.
- Acceptance: switching layouts keeps pane settings; replay works in the active pane only and other panes pause live polling while replay runs; tests for the layout state helper.

### B-06 Trade journal view (read-only first)
- Goal: review trades comfortably.
- In scope: a Journal page under **Run** that lists paper executions/trades from the existing paper API (account picker, date range, symbol filter), with per-trade P&L, costs, exit reason, and a per-day subtotal. Notes and tags per trade stored in `localStorage` behind a `journalNotesStore` module. CSV export of the visible rows (client-side).
- Out of scope: new backend routes. If a needed field is missing from the API, list it in the report.
- Acceptance: filters work; CSV opens in a spreadsheet with correct numbers (no float math: use the API strings); tests for the filter and CSV helpers.

### B-07 Strategy Studio usability
- Goal: build a strategy without touching JSON.
- In scope: form controls for everything the DSL already supports (entry/exit conditions with indicator, operator, value; stop, target; sizing; session filter; option selector fields; short actions), kept in sync with the JSON editor both ways; inline display of the validator's path-addressed errors next to the matching field; "Duplicate strategy" and "New from template".
- Out of scope: new DSL features (those are backend tasks).
- Acceptance: a strategy can be created, validated and saved using only the form; JSON and form stay in sync; tests for the form↔DSL mapping.

### B-08 Polish pass
- Loading, empty and error states on every data view; consistent number/date formatting (IST); names instead of IDs everywhere; a consistent PAPER / LIVE PAPER / SYNTHETIC / REAL badge component; dark/light theme toggle saved in `localStorage`.

## Track B tasks that wait for Track A (Claude will publish the API contract here)

| ID | Screen | Waits for |
|---|---|---|
| B-20 | Connections: add broker, enter keys, test, connect, status | A-02 API |
| B-21 | Settings: charges and margin tables, alert channels | A-05 API |
| B-22 | Signal sources and manual paper orders | A-06, A-08 API |
| B-23 | AI assistant panel | A-10 API |
| B-24 | Forex workspace | A-12 API |

## Track A tasks (Claude)

| ID | Task |
|---|---|
| A-01 | Broker contract (`app/brokers`): one interface, capability list, registry; Flattrade moved behind it with no behaviour change |
| A-02 | Broker connections: per-user, credentials encrypted at rest, Connections API (list, create, test, connect, disconnect); `.env` keys become a fallback |
| A-03 | Per-user ownership audit: every account, strategy, connection, alert setting scoped to its user; tests |
| A-04 | Dhan market-data adapter behind the contract (built against fakes; real check by the owner) |
| A-05 | Charges and margin as stored, versioned settings per broker/segment; API |
| A-06 | Signal-source plug point: strategy rules, webhook, Telegram reader all feed the same risk-checked order path |
| A-07 | Strategy features: multi-leg options, trailing stop, partial exit, time rules, per-trade loss limit |
| A-08 | Manual paper orders |
| A-09 | Telegram signal reader v1 (paper only) |
| A-10 | AI assistant v1 (idea → draft DSL, explain backtest); provider key in settings, off by default |
| A-11 | Backtest extras: real premiums when present, parameter sweep, compare |
| A-12 | Forex simulation P2.1–P2.3 |
| A-13 | Strategy-import plug point (for later bot analysis) |

## Monday (owner)
Flattrade real login, scrip-master and diagnostics checks (board LP-01..03), then the first live paper run at 09:15 IST.
