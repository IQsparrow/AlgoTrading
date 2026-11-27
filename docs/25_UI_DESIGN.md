# 25 — UI Design (final, whole app)

**Status: approved by the owner on 2026-11-28, including the Midnight theme (section 4).** Changes to this design go through a change request in `docs/00_VISION.md` §6.

This is the design every screen follows. Visual reference: the design canvas "Algo Platform UI Design" (link in `CONTINUE_HERE.md`). Where the canvas and this file differ, this file wins. API contracts are in `docs/22_WEEKEND_TRACKS.md`.

## 1. Design principles

1. **Truth before polish.** Every number shows where it came from: data source (SYNTHETIC / REAL), mode (PAPER / LIVE PAPER), rate status (RATES TO REVIEW / REVIEWED), IV source (assumed / market), AI output (AI draft / AI commentary). These labels are never hidden to save space.
2. **Safety is always one click away.** The kill switch and the feed status sit in the top bar on every screen. Destructive or server-wide actions ask for confirmation and say what will happen.
3. **One job per screen.** A screen answers one question: "What is the market doing?", "What are my rules?", "How did it test?", "What is running?", "How is the server set up?".
4. **Numbers are the content.** Prices, P&L and quantities are right-aligned, in a tabular-number font, with a sign and a colour, never colour alone.
5. **Calm by default.** A near-black canvas with quiet surfaces; colour is reserved for state (profit, loss, warning, live) and one ember accent. No gradients on surfaces, no decoration behind data.
6. **The same thing looks the same everywhere.** One badge component, one table style, one form style, one empty state.

## 2. Information architecture

Left sidebar (collapsible to icons; bottom tab bar on phones). Groups and screens:

| Group | Screen | Question it answers | Existing component |
|---|---|---|---|
| **Trade** | Chart | What is the market doing? | `TradingScreen`, `ChartPanel`, `Watchlist` |
| | Option chain | What do strikes cost now? | `OptionChain` |
| **Build** | Strategies | What are my rules? | `StrategyStudio` |
| | Backtests | How did the rules test? | `BacktestPanel` (becomes its own screen) |
| **Run** | Deployments | What is running and how is it doing? | `PaperPanel` |
| | Signals | What outside signals arrived? | new (B-22) |
| | Journal | What did I trade and why? | new (B-06) |
| | Daily summary | How did today go? | `DailySummary` |
| **System** | Connections | Which broker feeds the server? | `Connections` (B-20) |
| | Charges and margin | Which rates are in force? | new (B-21) |
| | AI | Which AI provider, how much used? | new (B-23) |
| | Alerts | Where do alerts go? | `AlertsPanel` |
| | Users | Who can sign in? (owner only) | new (B-25) |
| | Account | My password, theme | new (B-25) |

Members do not see Users, and see owner-only controls as disabled with the hint "Owner only".

## 3. App shell

```
┌──────────┬───────────────────────────────────────────────────────────────┐
│ Logo     │ Top bar: screen title · PAPER badge · market status · IST    │
│          │          clock · feed pill · kill switch · user menu         │
│ Sidebar  ├───────────────────────────────────────────────────────────────┤
│ 232 px   │ Page header: title, one-line purpose, primary action         │
│ (64 px   ├───────────────────────────────────────────────────────────────┤
│ folded)  │ Content (max-width 1600 px, 24 px padding, 16 px gaps)       │
└──────────┴───────────────────────────────────────────────────────────────┘
```

Top bar items, left to right:
- **Mode badge**: `PAPER` always; `LIVE PAPER` when a paper-live deployment is enabled.
- **Market status**: "NSE open · closes 15:30" or "NSE closed · opens Mon 09:15", from the sessions API.
- **Clock**: IST, 24-hour.
- **Feed pill**: broker name and state — grey "Not connected", green "Live · 1 s", amber "Stale · 14 s", red "Token expired". Click opens Connections.
- **Kill switch**: a red-outlined button "Kill switch"; when on it is solid red "KILL SWITCH ON" and a full-width red banner appears under the top bar on every screen. Owner only to change; everyone sees the state.
- **User menu**: email, role, Account, Sign out.

Banners (full width, under the top bar, stack in this order): kill switch on → feed halt / token expired → restart needed to switch broker → rates to review (dismissible per session).

## 4. Design tokens — "Midnight" theme

The look: a near-black canvas, quiet slate surfaces with hairline borders, white ink, **white pill buttons** for the primary action, **pill tabs and chips**, large tight headings, small monospace captions, and one warm **ember** accent used sparingly (active marker, links, focus). The mood follows the reference the owner chose (hedgewall.in): dark, calm, premium. It is our own palette and our own layouts; do not copy that site's logo, artwork, text or exact colours.

Dark is the default; a light theme uses the same token names. Put these in `frontend/src/styles.css` as CSS variables and use only the variables in components.

**Colour**

| Token | Dark | Light | Use |
|---|---|---|---|
| `--bg` | `#08090B` | `#F6F7F9` | App background, sidebar, top bar |
| `--surface` | `#111317` | `#FFFFFF` | Cards, panels, drawers |
| `--surface-2` | `#1A1D23` | `#F0F2F5` | Inputs, table header, hover, neutral chips |
| `--surface-inset` | `#0C0E11` | `#F3F4F6` | Rule rows, code, wells |
| `--border` | `#262A32` | `#D8DEE6` | Hairlines |
| `--border-strong` | `#3A404C` | `#B9C2CE` | Dashed guides, emphasis |
| `--text` | `#F4F5F7` | `#14171C` | Primary text |
| `--text-2` | `#A4ABB8` | `#55616E` | Secondary text, labels |
| `--text-3` | `#CDD2DB` | `#39424D` | Body text on cards |
| `--primary` | `#F4F5F7` | `#14171C` | Primary button fill (text is `--bg`) |
| `--selected` | `#23262E` | `#E6EAF0` | Selected chip, tab, nav item, mode badge |
| `--accent` | `#F2A65A` | `#B5621A` | Ember: active marker, links, focus ring, logo |
| `--up` | `#34C98E` | `#0E8A5F` | Profit, buy, rising |
| `--down` | `#F0647A` | `#C8323F` | Loss, sell, falling |
| `--warn` | `#E5C453` | `#8F6F0A` | Needs review, stale |
| `--danger` | `#E5484D` | `#C62A2F` | Kill switch, destructive |
| `--info` | `#8E9BFF` | `#4553C9` | AI labels |

Tinted badge backgrounds: up `#12382C`, down `#3A1C20`, warn `#3A2E14`, danger `#3A1518`, info `#232A5C`, each with a light text of the same hue. Colour is never the only signal: profit and loss carry `+` / `−` and an arrow; states carry text.

**Type**: Inter for text; `"IBM Plex Mono"` with `font-variant-numeric: tabular-nums` for every price, quantity, P&L, time and id, and for small uppercase captions.

| Role | Size / weight |
|---|---|
| Page title | 22 / 700, letter-spacing −0.02em |
| Section title | 15 / 600 |
| Body | 14 / 400 |
| Label, table header | 12 / 500, `--text-2` |
| Caption (sidebar groups, chart captions) | 11 / 500 mono, uppercase, letter-spacing 0.08em |
| KPI value | 24 / 600 mono |
| Badge | 11 / 600 |

**Shape**: buttons, chips, badges, segmented tabs and the feed pill are **pills** (radius 999). Inputs and nav items radius 8. Cards and drawers radius 14. Borders are 1 px hairlines; no shadows on the dark theme, no gradients on surfaces.

**Buttons**: primary = white pill with dark text (one per view); secondary = `--surface-2` pill with a hairline; ghost = text only; danger = red-outlined pill (solid red only for an active kill switch); AI action = `--info` tinted pill.

**Spacing**: 4-px scale: 4, 8, 12, 16, 24, 32. Card padding 16. Gap between cards 16. **Row height**: tables 36, dense tables 30. **Touch target**: 44 on phones.

**Optional atmosphere** (login and empty states only, never behind data): a very faint warm glow at the top of the page. No starfield or artwork copied from the reference.

## 5. Components (build once, reuse)

| Component | Rules |
|---|---|
| **Badge** | One component, variants: `paper`, `live-paper`, `synthetic`, `real`, `review`, `reviewed`, `ai`, `owner`, `status` (neutral). 11 px, uppercase, 6 px radius, tinted background + matching text. |
| **StatusPill** | Dot + text for feed and deployment state (Running, Paused, Halted, Stopped). |
| **KpiCard** | Label, big mono value with sign, small context line ("realized", "includes open positions at mark"). Four across on desktop, two on phones. |
| **DataTable** | Sticky header, right-aligned numbers, zebra off, row hover, optional sticky first column, horizontal scroll inside its own box, empty state inside the table frame, "names over ids" (symbol, expiry, strike — never a UUID). |
| **Money / Delta** | Formats a backend string (no float math). `+1,234.50` green with ▲, `−1,234.50` red with ▼, `0.00` neutral. |
| **Form** | Label above input, hint below, error below in `--down` with the validator's message; path-addressed errors attach to their field. Secret fields are password inputs, never prefilled, with "saved — leave blank to keep". |
| **Button** | Primary (solid accent), secondary (outline), ghost, danger (outline red; solid red only for the kill switch). One primary per view. Busy state shows a spinner and disables. |
| **ConfirmDialog** | Title says the action; body says the consequence in one or two sentences; destructive confirm is the red button on the right. |
| **Banner** | Info / warn / danger, full width, icon + text + optional action. |
| **EmptyState** | Icon, one sentence on what belongs here, one primary action. |
| **Tabs** | Underline tabs inside a screen (for example Deployment: Positions · Orders · Ledger · Risk events · Signals). |
| **Drawer** | Right-side panel, 420 px, for create/edit forms so the list stays visible. Full screen on phones. |
| **Toast** | Bottom-right, 4 s, for results of an action. Errors stay until dismissed. |

Every data view has four states: loading (skeleton rows), empty (EmptyState), error (Banner with Retry), data.

## 6. Screens

### 6.0 Sign in
- **Layout**: two panels, no shell. Left (fills, hidden under 768 px): logo with a `PAPER TRADING` outline pill, a mono caption, a large headline with one ember phrase, one supporting sentence, three small cards (Build · Test · Run), and a footer line with server reachability (`GET /health`) and market status. A faint warm glow at the top of this panel is the only place a glow is used.
- **Right** (a centred column, max 380 px): "Sign in" title, one helper line, the error banner (only after a failed attempt), Email, Password with a Show/Hide button, and the primary white pill button "Sign in" (busy state "Signing in…", disabled while busy).
- Under the form: "Forgot your password? Ask the server owner to reset it." and "New here? Accounts are created by the server owner." There is no sign-up and no reset link, because neither exists.
- **Rules**: never prefill the email or password (remove the default `owner@local`); `autocomplete="username"` and `"current-password"`; Enter submits; focus starts on Email; a failed sign-in keeps the email, clears the password, focuses Password and shows "Could not sign in. Check the email and password." (do not say which one was wrong); a network failure shows "The server cannot be reached." with Retry; inputs are 44 px high; the token is stored exactly as today.
- After sign-in, open the last view (or Chart). If the session expires, return here with the notice "Your session ended. Sign in again."

### 6.1 Chart (Trade)
- **Layout**: watchlist rail 280 px (left, collapsible) · chart area (fills) · right rail 320 px (collapsible) with tabs **Positions** / **Signals** / **Notes**.
- **Chart toolbar** (one row, wraps): instrument search, timeframe chips, indicators, drawing tools, layout picker (1 / 2 / 4), replay, go-to-date, and a `SYNTHETIC`/`REAL` badge for the series shown.
- **Under the chart**: oscillator pane (RSI / MACD / ATR), then a slim strip with LTP, day change, bid/ask, data age.
- **Replay** turns the toolbar amber and shows "Replay · bars after the cursor are hidden".
- Strategy markers and paper fills draw on the chart when a strategy or deployment is selected.

### 6.2 Option chain (Trade)
- Header: underlying, expiry chips, as-of time, spot, badges for data source and IV source.
- Table: calls left, strike centre (sticky), puts right. Columns per side: OI, IV, Delta, Bid, Ask, LTP. ATM row highlighted; in-the-money cells tinted. Dense rows.
- Row click opens a drawer with the contract's Greeks and a "Use in strategy" action.

### 6.3 Strategies (Build)
- **Layout**: strategy list 280 px (left) · editor (centre) · right rail 360 px with tabs **Validation** / **AI draft** / **Versions**.
- **Editor** has two synced modes: **Form** (default) and **JSON**. Form sections: Basics, Indicators, Entry rules, Exit rules, Short rules, Option selector, Risk. Rule rows read as a sentence: `[EMA 9] [crosses above] [EMA 21]`.
- **Validation** tab lists issues; clicking one focuses the field.
- **AI draft** tab: idea text box, timeframe and segment, Draft button, then notes and a "Load into editor" button. The loaded draft shows an `AI DRAFT — REVIEW BEFORE SAVING` badge until saved.
- Primary action: **Save version** (disabled while invalid). Secondary: Backtest this version.

### 6.4 Backtests (Build)
- Header: strategy version, instrument, date range, and badges: data source, cost model, rate set, rate status.
- **KPI row**: Net P&L (realized), Final equity (includes open positions at mark), Win rate, Max drawdown, Trades, Costs.
- **Equity curve** card, then **Costs itemized** and **Exits by reason** side by side, then the **Trades** table.
- Right rail: **Explain (AI commentary)** with an optional question; unverified figures shown as a warning list.
- Actions: Re-run and compare (shows the result hash match), Deploy to paper.

### 6.5 Deployments (Run)
- **Top**: account picker and four KPI cards — Cash, Equity (at mark), Day P&L, Open positions — plus account kill switch and Reconcile.
- **Deployment cards** (one per deployment): instrument, strategy version, mode badge, signal source ("Rules" / "Outside signals"), state pill, cursor time, position summary, Pause / Resume / Step.
- **Selected deployment** tabs: Positions · Orders · Ledger · Risk events · Signals.
- **New deployment** opens a drawer: account, strategy version, instrument, mode (Paper / Live paper), signals come from (Strategy rules / Outside signals), lots, start.
- Live paper shows a `LIVE PAPER` badge and the feed age; a halt shows a danger banner inside the card with the reason.

### 6.6 Signals (Run)
- Deployment picker (outside-signal deployments only), three buttons Enter long / Enter short / Exit (each confirms), the timing note "Decided when the current bar closes; fills at the next bar's open", the signals table (time IST, source, action, status, reason, bar), and the Webhook box (Create / Rotate / Revoke; token shown once).

### 6.7 Journal and Daily summary (Run)
- Journal: filters (account, dates, symbol), trades table with per-day subtotals, notes and tags per trade, CSV export.
- Daily summary: date picker, KPI row, trades, risk events, data gaps.

### 6.8 System screens
All use the same pattern: a short explanation line, a list or table, and a right drawer for add/edit.
- **Connections**: live session card (broker, state, last tick, Connect / Disconnect), connections list with capability chips, Test, Set live, Edit, Delete.
- **Charges and margin**: "in force" banner (built-in or rate set vN, as-of, status), grouped form, history table, Activate with the "I checked these" checkbox.
- **AI**: provider card, model per use, monthly budget with a usage bar, default switch.
- **Alerts**: channel status, Send test.
- **Users** (owner): table with role and active switch, Add user drawer.
- **Account**: change password, theme, sidebar preference.

## 7. Responsive rules

| Width | Behaviour |
|---|---|
| ≥ 1280 | Full layout: sidebar + rails. |
| 768–1279 | Sidebar folded to icons; right rails become drawers opened by a button. |
| < 768 | Bottom tab bar (Chart, Strategies, Run, More); rails and lists become full-screen sheets; KPI cards two across; tables scroll inside their box with a sticky first column; touch targets 40 px. |

No horizontal page scroll at 360, 768 or 1280 px.

## 8. Accessibility

Real `<button>`, `<a>`, `<input>` + `<label>`; visible focus ring (2 px `--accent`, ember); text contrast ≥ 4.5:1 (including 11 px badges); icon-only buttons have `aria-label`; tables use `<th scope>`; dialogs trap focus and close on Esc; live regions announce feed halts and kill-switch changes.

## 9. Implementation rules (for Copilot)

- Tokens first: replace the current `:root` variables in `styles.css` with section 4 (keep old names as aliases until every component moves).
- Build the shared components (section 5) in `frontend/src/components/ui/` before restyling screens. No new UI library.
- Formatting helpers in `frontend/src/lib/format.ts` (money, delta, IST time, percent from a fraction string). No float arithmetic on money.
- Each screen task: shell fit → states (loading/empty/error) → responsive check at 360/768/1280 → vitest for helpers → browser walk.
- Order: **B-01 shell and tokens** → **UI-02 shared components** → Chart → Deployments → Strategies → Backtests → System screens (B-21, B-23, B-25, restyle B-20) → Signals (B-22) → Journal (B-06) → mobile pass (B-02) → polish (B-08).
