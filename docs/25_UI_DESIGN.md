# 25 — UI Design (final, whole app)

**Status: the owner approved the revised look and final dark palette on 2026-12-06 (`docs/30` section 3.6).** That approval supersedes the old Midnight values and sidebar. Changes to this design go through a change request in `docs/00_VISION.md` §6.

This is the design every screen follows. The complete written specification in `docs/30` section 3.6 is the source of truth; private canvas access is excluded for UX-1. API contracts are in `docs/22_WEEKEND_TRACKS.md`.

## 1. Design principles

1. **Truth before polish.** Every number shows where it came from: data source (SYNTHETIC / REAL), mode (PAPER / LIVE PAPER), rate status (RATES TO REVIEW / REVIEWED), IV source (assumed / market), AI output (AI draft / AI commentary). These labels are never hidden to save space.
2. **Safety is always one click away.** The kill switch and the feed status sit in the top bar on every screen. Destructive or server-wide actions ask for confirmation and say what will happen.
3. **One job per screen.** A screen answers one question: "What is the market doing?", "What are my rules?", "How did it test?", "What is running?", "How is the server set up?".
4. **Numbers are the content.** Prices, P&L and quantities are right-aligned, in a tabular-number font, with a sign and a colour, never colour alone.
5. **Calm by default.** A neutral near-black canvas with quiet surfaces; green, coral and amber carry meaning only. No blue, decorative coloured chart lines or gradients behind data.
6. **The same thing looks the same everywhere.** One badge component, one table style, one form style, one empty state.

## 2. Information architecture

Pick **India** or **Forex** in the header. The market preference is remembered per signed-in
user; it contains no credential. Both markets have the same eight top-navigation pills:

| Menu | India | Forex |
|---|---|---|
| Markets | Watchlist, underlyings and option chain | MT5 broker symbols and watch list |
| Chart | Indian chart | MT5 chart workspace; clearly labelled offline sample data source |
| Strategies | Strategy Studio | The same Strategy Studio |
| Backtests | Run, compare and sweep | Forex backtest and Trendline Breaker report |
| Automation | Deployments and signals | Bots; signals only when implemented |
| Activity | Journal and daily summary | Orders log, deals and bot results |
| Tools | Charges calculator | Position size and cost calculators |
| Settings | Shared sections below | Shared sections below |

Use the existing `Tabs` component when a menu groups several screens. Old stored view ids and
addresses still select their corresponding market, page and tab. Opening a screen belonging to
the other market switches the market; shared screens retain it.

**Settings** has linkable sections: Connections (Flattrade, MT5, Telegram, AI), Risk limits
(Indian paper accounts and each MT5 connection), Charges and margin, Alerts and reminders,
Users, Account. Members do not see Users and cannot reach it through a direct address.
Owner-only actions elsewhere keep their existing authorization and hints.

Risk forms live in Settings, not in Markets or Chart. Trading screens show a read-only summary
of the limits in use and a link to Settings. No regrouping changes order behavior or checks.

## 3. App shell

```text
Logo · India | Forex       Account · Connection · Market · Kill · Bell · IST · User
       Markets · Chart · Strategies · Backtests · Automation · Activity · Tools · Settings
One highest-priority full-width banner, if needed
Page title · one-line purpose · primary action
Full-width content, with existing screen panels and tabs
```

The header wraps in normal flow; it must not cover or intercept another control. Its right side
follows the current market:

- **Account**: PAPER for India, DEMO for an MT5 demo connection, SAMPLE for offline data.
- **Connection**: Flattrade session state in India; MT5 bridge online/offline and connection name
  in Forex. A chip links to the appropriate Settings section.
- **Market**: open/closed for the current market, retaining the existing session information.
- **One market kill switch**: Indian paper-global or selected MT5 connection, with a clear on
  state. Keep the existing API, authorization and confirmation before turning it off.
  MT5 screens do not repeat this switch.
- **Approvals bell**: waiting count and a tray with each request's existing expiry countdown,
  Approve and Reject actions. New arrivals produce a toast. An empty tray is reachable.
- **Clock**: 24-hour IST; UTC on hover.
- **User menu**: email, role, Account and Sign out.

The second row is centered on desktop. Below 768 px the pills scroll horizontally **inside
their own row**; the document never scrolls sideways.

The shell shows **at most one** full-width banner: current-market kill switch on, then not
connected/bridge offline, then the rates notice. Lower-priority status remains reachable from
the corresponding header chip. A panel's error and Retry stay inside that panel, not as another
full-width banner. Action results use toasts.

## 4. Design tokens - approved neutral theme

Dark is the default. The complete written specification in `docs/30` section 3.6 is the source
of truth, not the old Midnight palette. The owner explicitly excluded opening the private
canvas or requiring a Claude login for UX-1.

**Final dark colour values**

| Token | Value | Use |
|---|---|---|
| `--bg` | `#0c0c0d` | Page |
| `--chart` | `#101011` | Chart background |
| `--surface` | `#151516` | Cards |
| `--well` | `#1e1e20` | Inner rows, inputs, dock |
| `--raised` | `#29292c` | Highlighted tile |
| `--line` / `--line-strong` | white at 8% / 15% | Hairline borders and dividers |
| `--text` | `#f3f3f1` | Text |
| `--muted` | `#a6a6ab` | Labels and secondary text |
| `--ink` / `--on-ink` | `#f3f3f1` / `#0c0c0d` | Selected pill and primary action |
| `--up` | `#4fd1a1` | Up, buy, connected, approve |
| Text on green fill | `#06231a` | Contrast on the up fill |
| `--down` | `#ff8a7a` | Down, sell, kill switch, errors |
| `--wait` | `#e8b954` | Demo, approval, waiting, warnings |
| Meaning tints | corresponding meaning colour at 13% | Chip backgrounds |

Old token names may alias these values while existing screens migrate. Components use tokens,
never replacement hard-coded colours or colour fallbacks in `var()`. Links use text colour
and underlining; focus rings use text colour. Equity and indicator lines are neutral. There is
**no blue** in either theme. Meaning colours always accompany a sign or state label.

The Account screen's Dark / Light choice remains available. **Light is not yet designed**:
retain its existing values except blue accents/tints, using the same structure and token names.
This is compatibility, not approval of a new light palette.

**Type**: self-host **Urbanist**, weight 500 for body text and 600 for titles, and **JetBrains
Mono** with `font-variant-numeric: tabular-nums` for every price, size and amount. Keep both
font licences with the assets. No network font request is made at runtime.

| Role | Size / weight |
|---|---|
| Page title | 34 / 600, slightly tight letter spacing |
| Card title | 17 / 600 |
| Body | 14 / 500 |
| Label, table header | 12.5 / 500, muted |
| Large number | 30 to 34, mono with tabular figures |

**Shape**: cards use 24 px corners, a hairline border and soft shadow. Inner rows and inputs
use 14 to 18 px corners. Buttons, chips and segmented controls are pills.

**Buttons**: primary = neutral ink fill with dark text (one main action per screen);
secondary = quiet well with a hairline; ghost = text; danger = coral outline, clearly filled
when the kill switch is on. AI labels are neutral, not a decorative meaning colour.

**Motion**: 180 to 200 ms ease only for hover, selection and tab changes. Prices do not
animate. Honor `prefers-reduced-motion`.

**Spacing**: retain the 4-px scale (4, 8, 12, 16, 24, 32), 16 px card gaps and existing table
row heights. Phone controls remain reachable without page-level horizontal scrolling.

## 5. Components (build once, reuse)

| Component | Rules |
|---|---|
| **Badge** | One component, variants: `paper`, `live-paper`, `synthetic`, `real`, `review`, `reviewed`, `ai`, `owner`, `status` (neutral). Pill shape, semantic tint or neutral background, with a state label. |
| **StatusPill** | Dot + text for feed and deployment state (Running, Paused, Halted, Stopped). |
| **KpiCard** | Label, big mono value with sign, small context line ("realized", "includes open positions at mark"). Four across on desktop, two on phones. |
| **DataTable** | Sticky header, right-aligned numbers, zebra off, row hover, optional sticky first column, horizontal scroll inside its own box, empty state inside the table frame, "names over ids" (symbol, expiry, strike — never a UUID). |
| **Money / Delta** | Formats a backend string (no float math). `+1,234.50` green with ▲, `−1,234.50` red with ▼, `0.00` neutral. |
| **Form** | Label above input, hint below, error below in `--down` with the validator's message; path-addressed errors attach to their field. Secret fields are password inputs, never prefilled, with "saved — leave blank to keep". |
| **Button** | Primary (neutral ink fill), secondary (outline), ghost, danger (coral outline; filled when the kill switch is on). One primary per view. Busy state shows a spinner and disables. |
| **ConfirmDialog** | Title says the action; body says the consequence in one or two sentences; destructive confirm is the red button on the right. |
| **Banner** | Info / warn / danger, full width, icon + text + optional action. |
| **EmptyState** | Icon, one sentence on what belongs here, one primary action. |
| **Tabs** | Pill tabs inside a screen (for example Deployment: Positions · Orders · Ledger · Risk events · Signals). |
| **Drawer** | Right-side panel, 420 px, for create/edit forms so the list stays visible. Full screen on phones. |
| **Toast** | Bottom-right, 4 s, for results of an action. Errors stay until dismissed. |

Every data view has four states: loading (skeleton rows), empty (EmptyState), error (Banner with Retry), data.

## 6. Screens

### 6.0 Sign in
- **Layout**: two panels, no shell. Left (fills, hidden under 768 px): logo with a `PAPER TRADING` outline pill, a mono caption, a large headline with one ember phrase, one supporting sentence, three small cards (Build · Test · Run), and a footer line with server reachability (`GET /health`) and market status. A faint warm glow at the top of this panel is the only place a glow is used.
- **Right** (a centred column, max 380 px): "Sign in" title, one helper line, the error banner (only after a failed attempt), Email, Password with a Show/Hide button, and the primary white pill button "Sign in" (busy state "Signing in…", disabled while busy).
- Under the form: "Forgot your password? Ask the server owner to reset it." and "New here? Accounts are created by the server owner." There is no sign-up and no reset link, because neither exists.
- **Rules**: never prefill the email or password (remove the default `owner@local`); `autocomplete="username"` and `"current-password"`; Enter submits; focus starts on Email; a failed sign-in keeps the email, clears the password, focuses Password and shows "Could not sign in. Check the email and password." (do not say which one was wrong); a network failure shows "The server cannot be reached." with Retry; inputs are 44 px high. Credentials and session tokens must not be written to browser storage; keep the signed-in token in memory.
- After sign-in, open the last view (or Chart). A reload or a new tab stays signed in; the page renews its short token quietly (D127). Only when the session itself ends (7 days unused, a password change, Sign out) return here with the notice "Your session ended. Sign in again."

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
- **Account**: change password and Dark / Light theme choice. The shell remembers the market per user, not a sidebar preference.

## 7. Responsive rules

| Width | Behaviour |
|---|---|
| ≥ 1280 | Full-width content below the two header rows; existing rails fit beside the content. |
| 768–1279 | Header wraps without overlap; existing rails collapse or become drawers. |
| < 768 | Top pill row scrolls inside itself; rails and lists become sheets; KPI cards two across; tables scroll inside their own box. |

No horizontal page scroll at 360, 768 or 1280 px.

## 8. Accessibility

Real `<button>`, `<a>`, `<input>` + `<label>`; visible text-colour focus ring; text contrast
at least 4.5:1; icon-only buttons have `aria-label`; tables use `<th scope>`; dialogs trap focus
and close on Esc; live regions announce feed halts, kill-switch changes and new approvals.

## 9. Implementation rules (for Copilot)

- Tokens first: replace the current `:root` variables in `styles.css` with section 4 (keep old names as aliases until every component moves).
- Build the shared components (section 5) in `frontend/src/components/ui/` before restyling screens. No new UI library.
- Formatting helpers in `frontend/src/lib/format.ts` (money, delta, IST time, percent from a fraction string). No float arithmetic on money.
- Each screen task: shell fit → states (loading/empty/error) → responsive check at 360/768/1280 → vitest for helpers → browser walk.
- Order: **B-01 shell and tokens** → **UI-02 shared components** → Chart → Deployments → Strategies → Backtests → System screens (B-21, B-23, B-25, restyle B-20) → Signals (B-22) → Journal (B-06) → mobile pass (B-02) → polish (B-08).
