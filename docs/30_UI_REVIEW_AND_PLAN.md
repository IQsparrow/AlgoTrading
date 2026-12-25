# 30 - UI review and fix plan

Status: structure proposed 2026-12-05; look and palette (section 3.6) approved by the owner
2026-12-06. UX-1 implementation and verification are complete. UX-2 is done inside task C-1
(one chart engine and one chart workspace for every market, 2026-12-09; section 8), checked in
a browser on the Mac the same day; the VPS walk with live MT5 data is still to do. UX-3
(messages) is done (section 9). UX-4 (tokens and density) is done (section 10). UX-5 (forms) is
done (section 11). UX-1b (Home) is done (section 12). The UX plan in section 4 is complete.

How this review was done: by reading the frontend code at commit `45490b2` (navigation, shell,
every screen's layout, the stylesheet). The app was **not** opened in a browser for this review,
because the Mac copy has no MT5 or broker data to show. The owner's subsequent VPS walkthrough
uses word descriptions and page-script measurements instead of screenshots.

`docs/25_UI_DESIGN.md` stays the design reference (theme, tokens, components). This document
covers what has drifted from it since MT5, bots, Trendline Breaker and F&O were added, and the
order to fix it.

## 1. Summary

The building blocks are in good shape. The problem is how screens are put together.

- The shared components are used almost everywhere (217 `Button` against 26 raw buttons, 41
  `DataTable` against 7 raw tables), so the app does not need a redesign of its parts.
- Each new feature was added as one more panel on an existing screen and one more item in the
  sidebar. Nothing was ever taken away or regrouped. That is why it feels crowded and repetitive.
- The fix is mostly structure: fewer navigation items, one layout for every chart screen, one
  place for status messages, and a clean-up of sizes and colours.

## 2. What is wrong, with evidence

### 2.1 Navigation has grown to 20 items and mixes two ideas

| Group | Items today |
|---|---|
| Trade | Chart, Option chain |
| Build | Strategies, Backtests |
| Run | Deployments, Signals, Journal, Daily summary |
| Forex | Pairs and chart, Calculators, Forex backtest, Markets (MT5), Bots (MT5), MT5 |
| System | Connections, Charges and margin, AI, Alerts, Users, Account |

- Trade, Build and Run are grouped by **activity** but silently mean the Indian market. Forex is
  grouped by **market** and holds its own chart, backtest, bots and connection screen. The same
  kind of screen therefore lives in two different places depending on the market.
- Names are inconsistent: "Bots (MT5)" and "Deployments" are the same idea; "MT5" is a connection
  screen but sits beside trading screens; "Pairs and chart" is the offline sample but reads like
  the main Forex chart.
- The Telegram signals task (T-1) and the Indian chart task (I-3) will each add more items if the
  structure is not fixed first.

### 2.2 Three chart screens, three layouts

| Screen | File | Lives in |
|---|---|---|
| Indian chart | `TradingScreen.tsx`, `ChartPane.tsx` | inside the app shell |
| Forex sample chart | `fx/FxChartScreen.tsx` | inside the app shell |
| MT5 chart workspace | `mt5/Mt5ChartWorkspace.tsx` | its own page, outside the shell, with a "Back to the app" button |

They share `ChartPanel`, but the toolbar, indicator controls, replay bar position and side panels
are arranged differently in each. A user who learns one has to relearn the next. I-3 as written
would add a fourth.

### 2.3 The MT5 chart workspace stacks everything on one page

In order, the page shows: header with kill switch, connection line, up to six banners, symbol
search and timeframes, the chart, a status line, the replay bar, then a right column with the
order ticket, indicators, Trendline Breaker settings and the watch list all open at once, then
below the chart an account panel, an orders log and the risk settings form.

- Eleven separate blocks compete with the chart, which is the reason the screen exists.
- The right column is four cards tall, so the order ticket or the watch list is usually off screen.
- Risk settings (changed rarely) sit on the same page as the order ticket (used constantly).
- The Markets screen repeats the account panel, orders log, risk form and kill switch.

### 2.4 Too many messages

- 138 `Banner` uses across the screens, plus 31 `role="alert"` and 62 `role="status"` blocks.
- 243 uses of the small hint text style. Many controls carry a sentence of explanation that is
  always visible.
- The shell already has a banner stack and an approval banner, and each screen then adds its own
  (offline, replay, read-only, not found, retry). Several can show at the same time, which pushes
  the content down and trains the eye to ignore them.

### 2.5 The top bar is built for the Indian market only

It shows the IST clock, the exchange status and the Flattrade connection pill on every screen.
On MT5 screens the facts that matter (which demo account, bridge online or not, the MT5 kill
switch) are inside the page instead. There are two kill switches (Indian paper in the shell, MT5
inside each MT5 screen) with no single place that says what is stopped.

### 2.6 Sizes and colours have drifted from the tokens

| Measure | Found in `styles.css` (2,191 lines) | Should be |
|---|---|---|
| Hard-coded colours outside the tokens | 45 different values, 58 uses | 0 |
| Font sizes | 13 different (11, 12, 13, 14, 15, 16, 18, 20, 22, 24, 40 px and two rem values) | 5 |
| Most used font size | 12 px (44 rules) | 13 or 14 px for body text |
| Corner radius values | 9 different | 3 |
| Spacing values | 18 different | 6 |
| Screen-width breakpoints | 10 different | 3 |
| MT5-only style rules | 113, the largest group in the file | shared layout classes |

The MT5 styles were written with fallback colours such as `var(--up, #26a69a)`, so they can look
slightly different from the rest of the app. Much of the text is 11 or 12 px, which is small for
tables of prices read all day.

### 2.7 Settings are scattered

Connections, MT5 connections, Telegram, AI keys, risk limits (Indian), MT5 risk settings, charges,
alerts and the login reminder each live in a different place, some under System, some inside a
trading screen.

## 3. Target design

### 3.1 Navigation: pick the market once, then the same menu for both

A market switch in the top header: **India** or **Forex**, remembered per signed-in user.
The centered pill row below it is the same shape for both, so a screen is always found in the
same place. Section 3.6 supersedes the original sidebar proposal.

| Menu item | India | Forex |
|---|---|---|
| Markets | Watchlist, underlyings, option chain | Broker symbols, watch list |
| Chart | Chart workspace | Chart workspace |
| Strategies | Strategy Studio (shared) | Strategy Studio (shared) |
| Backtests | Backtests, compare, sweep | Forex backtest, Trendline Breaker report |
| Automation | Deployments, signals | Bots, signals |
| Activity | Orders, journal, daily summary | Orders, deals, results |
| Tools | Charges calculator | Position size and cost calculators |

Below that, one **Settings** entry for both markets with sections: Connections (Flattrade, MT5,
Telegram, AI), Risk limits, Charges and margin, Alerts and reminders, Users, Account.

That is 7 items per market plus Settings, instead of 20. The offline Forex sample moves inside
Chart and Backtests as a labelled data source, not a menu item.

### 3.2 One chart workspace layout for every market

```
+--------------------------------------------------------------+
| symbol search | timeframes | indicators | replay | new tab   |  toolbar, one row
+----------------------------------------------+---------------+
|                                              | Trade | Watch |  right rail: tabs,
|                 chart                        | Info          |  one panel at a time,
|             (at least 70% wide)              |               |  can be hidden
|                                              |               |
+----------------------------------------------+---------------+
| Positions | Orders | History | Bot decisions | Log           |  bottom dock: tabs,
+--------------------------------------------------------------+  can be collapsed
```

- The workspace stays inside the app shell. "Open in new tab" still works with the market-aware header.
- Indicators, including Trendline Breaker, open from one "Indicators" button into a list with
  settings. Trendline Breaker is an entry in that list, not its own card.
- Replay controls sit in the toolbar and expand into one row only while replay is on.
- Risk settings leave the chart and move to Settings. The chart keeps a small read-only line
  ("max 0.10 lots, 2 of 3 positions used") that links there.
- The India, Forex sample and MT5 charts all use this one layout component. Market differences
  are data and which right-rail tabs exist, not separate screens.

### 3.3 One place for status

| Kind of message | Where it goes |
|---|---|
| Connection state, account type, market open or closed | Chips in the top bar, always visible |
| Something that stops trading (kill switch on, bridge offline, not logged in) | One banner under the top bar, at most one at a time, highest priority wins |
| An approval request | A tray opened from a bell in the top bar with a count, plus a toast when one arrives |
| A problem with one panel (failed to load, refused) | Inside that panel, with Retry |
| The result of an action | A toast |
| Help text | A "?" tooltip or a collapsed "How this works", not a permanent sentence |

Rule: a screen never shows more than one full-width banner.

### 3.4 Top bar that follows the market

Left to right: market switch state, account chip (PAPER, DEMO, or SAMPLE), connection chip for
that market (Flattrade session or MT5 bridge), market open or closed, one kill switch for the
current market with a clear "on" state, approvals bell, clock (IST, with UTC on hover), user menu.

### 3.5 Sizes and colours

- Type: 12 px for labels and table headers only, 13 px tables, 14 px body, 16 px section titles,
  20 px page titles. Numbers use the mono font with tabular figures.
- Spacing: 4, 8, 12, 16, 24, 32 px only. Corner radius: 4, 8 and fully round only.
- Breakpoints: 768 px (phone), 1280 px (laptop), 1600 px (wide) only.
- Every colour comes from a token. No fallback colours in `var()`.
- The MT5 style rules are replaced by the shared layout classes; market-specific rules remain only
  where something really is specific.

### 3.6 Visual direction (added 2026-12-06)

The written specification in this section is complete and is the source of truth for UX-1
(owner clarification, 2026-12-06). The private canvas link is historical reference only:
https://claude.ai/artifact/MjRmCk6ZuzVGtWhiKrFUfm. Do not require a Claude login or copy its code.
The approved values replace the old "Midnight" tokens in `docs/25` section 4 and the sidebar
proposal in 3.1.

- **Font:** Urbanist (open licence) for all text, weight 500 for body and 600 for titles, with
  slightly tight letter spacing on large titles and numbers. JetBrains Mono with tabular figures
  for every price, size and amount.
- **Navigation moves to the top:** the market switch and the seven menu items become one row of
  pills under the header instead of a sidebar, so the content gets the full width. On a phone the
  pills wrap or scroll. This replaces the sidebar described in 3.1; the items are the same.
- **Home screen:** a new first screen per market with one sentence that says what is running and
  what is waiting, four number tiles, the account equity curve, the approvals waiting for the
  owner, the automation list and the watch list.
- **No blue.** The owner does not want blue anywhere: not as an accent, a link colour, a focus ring,
  a chart line or a tinted background. The palette is neutral with three meaning colours.
- **Colour grading (final values, dark theme).** Every text pair below was measured; all pass the
  4.5:1 contrast rule with room to spare.

  | Token | Value | Used for |
  |---|---|---|
  | `--bg` | `#0c0c0d` | Page |
  | `--chart` | `#101011` | Chart background |
  | `--surface` | `#151516` | Cards (24 px corners, hairline border, soft shadow) |
  | `--well` | `#1e1e20` | Inner rows, inputs, the dock (14 to 18 px corners) |
  | `--raised` | `#29292c` | A highlighted tile |
  | `--line` / `--line-strong` | white at 8% / 15% | Borders and dividers |
  | `--text` | `#f3f3f1` | Text (17.6:1 on the page, 16.4:1 on a card) |
  | `--muted` | `#a6a6ab` | Labels and secondary text (7.5:1 on a card) |
  | `--ink` / `--on-ink` | `#f3f3f1` / `#0c0c0d` | The selected pill and the one main action on a screen |
  | `--up` | `#4fd1a1` | Up, buy, connected, approve (9.5:1 on a card); text on a green fill is `#06231a` |
  | `--down` | `#ff8a7a` | Down, sell, kill switch, errors (8.0:1) |
  | `--wait` | `#e8b954` | Demo, approval, waiting, warnings (10.0:1) |
  | tints | the meaning colour at 13% | Chip backgrounds behind text of the same colour |

  Links are the text colour, underlined. The focus ring is the text colour. The equity line and
  indicator lines are neutral; only up, down and waiting carry colour, and never for decoration.
  Up and down also differ in lightness and always come with a sign or a word, so they do not rely
  on hue alone.
- **Motion:** 180 to 200 ms ease on hover, selection and tab changes only. No motion on prices.
  Respect the reduced-motion setting.
- **Floating dock:** search, new order and settings in a small pill at the bottom of long screens.
- **Size and spacing:** body 14 px, labels 12.5 px, card titles 17 px, page title 34 px, large
  numbers 30 to 34 px. This supersedes the five sizes in 3.5; the rule of a small fixed scale stays.
- A light theme uses the same structure with a warm off-white page; not in the first pass.

### 3.7 Forms

- Long forms (new bot, new signal deployment, strategy) become steps with a summary at the end.
- The order ticket shows only what the chosen order type needs; advanced fields are collapsed.
- A table offers at most six columns by default, with a column chooser for the rest.

## 4. Order of work

Each task is one Copilot prompt. Screens keep working after every task.

| Task | What | Why this order |
|---|---|---|
| UX-0 | Walk every screen at desktop and 390 px on the VPS, recording words and page-script widths, banner count, font and body colour. No screenshots or code change. | Confirms this review against the real app and gives a before baseline. |
| UX-1 | Navigation and shell: market switch, the seven-item menu, Settings with sections, market-aware top bar, approvals tray. | Everything else is placed inside this. |
| UX-2 | One chart workspace layout (toolbar, right rail tabs, bottom dock), used by the MT5 chart first, then the Forex sample chart. | Must come **before I-3**, so the Indian chart is built on it instead of becoming a fourth layout. |
| I-3 | Indian chart for any instrument, built on the UX-2 workspace. | Already written; add "use the shared workspace layout from UX-2". |
| UX-3 | Messages: the one-banner rule, panel-level errors, toasts, hints into tooltips. | Touches every screen, so it follows the layout work. |
| UX-4 | Tokens and density: remove hard-coded colours, the type and spacing scales, three breakpoints, delete unused rules. | Safe once layouts are stable. |
| UX-5 | Forms: step-by-step create flows, slimmer order ticket, table column chooser. | Last, on top of the settled layout. |

**Owner approved the look in section 3.6 on 2026-12-06 (palette final, no blue).** That changes the
order slightly: UX-1 now also applies the font and the colour tokens, and builds the top pill
navigation instead of a sidebar, so every later task lands in the approved look. The Home screen is
its own task, UX-1b, after UX-1 (it needs a small summary route). UX-4 shrinks to removing what is
left of the old sizes, spacing and breakpoints.

T-1 (Telegram signals) can run after UX-1, so its screens land in Automation > Signals instead of
a new menu item.

## 5. How to check it worked

- Each market has the same eight top-navigation pills, including Settings; there is no sidebar.
  (Nine since UX-1b: Home is first, and each market opens on it; section 12.)
- UX-2 acceptance (not UX-1): every chart screen uses the same layout component, with one
  toolbar, one right rail and one dock. At 1440 x 900 the chart occupies at least 70% of the
  width and 60% of the height with the default layout.
- No screen shows more than one full-width banner in any state.
- Theme colours use the final token table in 3.6, with no blue or colour fallbacks in `var()`.
  Report remaining hard-coded colours by count and location; remaining density cleanup belongs
  to UX-4.
- Every screen works at 390 px wide without sideways scrolling.
- On this Windows embedded browser, do not save screenshots. For each visited screen record a
  word description, document scrollWidth/clientWidth, full-width banner count and computed body
  font/background. Check Chart, Markets, Automation and Settings at 390 px, not 1 px.
- All existing frontend tests still pass; tests that assert old menu names are updated with them.

## 6. Not decided yet

- India/Forex switching and top pill navigation are approved for UX-1; the Home screen and
  floating dock remain separate follow-up work.
- Two or four charts side by side: decided in C-1 (D122). Every market offers 1, 2 or 4 charts,
  each with its own instrument and timeframe, with an optional synced crosshair.
- A light theme. Not in this plan; the tokens make it possible later.

## 7. UX-1 implementation and verification

UX-1 is done. The owner approved amending the second frontend commit to finish
remaining requirements, while keeping the requested three-commit structure. No backend or
order-path change is part of this task.

### Legacy screen map

| Old id/address | New location |
|---|---|
| `chart` | `#/india/chart` |
| `chain` | `#/india/markets/chain` |
| `strategies` | `#/<current-market>/strategies` |
| `backtests` | `#/india/backtests/runs` (Run, Sweep, Compare) |
| `deployments` | `#/india/automation/deployments` |
| `signals` | `#/india/automation/signals` |
| `journal` | `#/india/activity/journal` |
| `summary` | `#/india/activity/summary` |
| `fx-chart` | `#/forex/chart`, with broker and labelled offline sample sources |
| `fx-tools` | `#/forex/tools/calculators` |
| `fx-backtest` | `#/forex/backtests/fx` |
| `mt5` | Forex market, `#/forex/settings/connections/mt5` |
| `mt5-markets` | `#/forex/markets/symbols` |
| `mt5-bots` | `#/forex/automation/bots` |
| `connections` | India market, `#/india/settings/connections/flattrade` |
| `rates` | India market, `#/india/settings/charges` |
| `ai` | `#/<market>/settings/connections/ai` |
| `alerts` | `#/<market>/settings/alerts` |
| `users` | `#/<market>/settings/users` (owner only) |
| `account` | `#/<market>/settings/account` |
| `#/mt5/chart?...` | Forex Chart inside the shell, retaining query context |
| Broker `?flattrade` redirect | Settings > Connections > Flattrade |

Shared Settings addresses retain the current market; an explicitly Forex legacy screen
switches it. The market preference is per user. Credentials and session tokens are memory-only,
not browser-storage preferences. (Since D127 a reload stays signed in: the short access token is
still memory-only and is renewed from an httpOnly session cookie that page scripts cannot read.)

### Screenshot-free browser walk

The owner signed in and shared the embedded app tab. No screenshot was captured or saved.
Each row was measured with a page script. **Every row's computed body font was
`Urbanist, system-ui, -apple-system, "Segoe UI", sans-serif` and background was
`rgb(12, 12, 13)`.** Both self-hosted font requests came from `http://localhost:5173/fonts/`;
`document.fonts.check` passed for Urbanist and JetBrains Mono.

Desktop viewport: 1440 x 900. Width columns are document `scrollWidth / clientWidth`, not
viewport width. A vertical scrollbar can reduce both equally to 1425 or, at 390 px, 375.
Full-width banners were counted as shell `.banner:not(.notice)`; `.notice` messages remain
inside their owning panels. Forex had no shell banner because the bridge was online and the
existing session had already dismissed the rates notice; India showed its disconnected banner.

| Market / screen | Words observed | Widths | Full-width banners |
|---|---|---|---|
| India Markets | Option chain, Watchlist and Underlyings tabs; labelled synthetic/live source | 1440 / 1440 | 1 |
| India Chart | Chart canvases, drawing tools and Positions / Signals / Notes | 1440 / 1440 | 1 |
| India Strategies | Templates, shared editor, Form / JSON / Graph and validation/AI/version tabs | 1440 / 1440 | 1 |
| India Backtests | Run / Sweep / Compare; no run selected | 1440 / 1440 | 1 |
| India Automation | Paper accounts, KPI tiles, deployments, read-only limits and Signals tab | 1425 / 1425 | 1 |
| India Activity | Journal filters, KPI tiles and trade table; Daily summary tab | 1440 / 1440 | 1 |
| India Tools | Charges calculator with an honest built-in placeholder-rates notice | 1440 / 1440 | 1 |
| India Settings | Six section tabs and four connection tabs | 1440 / 1440 | 1 |
| Forex Markets | Broker symbol search, watchlist and demo account panel | 1425 / 1425 | 0 |
| Forex Chart | Broker workspace, limits/Settings link and labelled offline sample source | 1425 / 1425 | 0 |
| Forex Strategies | Same shared strategy editor | 1440 / 1440 | 0 |
| Forex Backtests | Forex simulation form and Trendline Breaker report; broker-backtest limitation local | 1440 / 1440 | 0 |
| Forex Automation | Five named stopped bots; server bots-off warning local | 1440 / 1440 | 0 |
| Forex Activity | Orders log table, Deals and Bot results tabs | 1440 / 1440 | 0 |
| Forex Tools | Position-size and cost calculators | 1440 / 1440 | 0 |
| Forex Settings | Same shared settings, Forex status in header | 1440 / 1440 | 0 |
| Settings Connections | Flattrade not connected; MT5 online/demo; Telegram reader off/no chats; AI no provider | 1440 / 1440 | 0 |
| Settings Risk limits | Paper-account limits/account kill control and per-MT5 risk form | 1440 / 1440 | 0 |
| Settings Charges and margin | F&O/equity/margin forms, rate history and local placeholder notice | 1425 / 1425 | 0 |
| Settings Alerts and reminders | Alerts and holiday/calendar settings | 1440 / 1440 | 0 |
| Settings Users | Owner-only user management table | 1440 / 1440 | 0 |
| Settings Account | Profile, password form and Dark / Light choice | 1440 / 1440 | 0 |
| Approvals tray | Bell opened drawer: "No orders are waiting for approval." | 1440 / 1440 | 0 |

All grouped legacy tabs were also opened: India Watchlist, Underlyings, Sweep, Compare,
Signals and Daily summary; Forex Trendline Breaker report, Deals and Bot results. All measured
1440 / 1440, with one India banner and zero Forex banners. The report showed its symbol/date/
parameter form, not a run result; no report, order or deployment was submitted.

Narrow viewport: **390 x 844**, not the browser's literal minimum. The pill row's own
scrollWidth was 711, while its clientWidth was 390 or 375; it scrolls inside itself.

| Market / screen | Words observed | Widths | Full-width banners |
|---|---|---|---|
| India Markets | Same market tabs; chain table scrolls inside its panel | 390 / 390 | 1 |
| India Chart | Chart and tools fit within the document | 390 / 390 | 1 |
| India Automation | KPI/deployment content with locally scrollable tables | 390 / 390 | 1 |
| India Settings | Section pills scroll locally; connection content wraps without clipping | 390 / 390 | 1 |
| Forex Markets | Broker/account tables scroll locally | 375 / 375 | 0 |
| Forex Chart | Chart/tool panels and locally scrollable watchlist | 375 / 375 | 0 |
| Forex Automation | Named bot rows in a locally scrollable table | 390 / 390 | 0 |
| Forex Settings | Same section pills; connection content wraps without clipping | 390 / 390 | 0 |

At 390, 869 and 1440 px in **both** markets, the user menu opened by an actual pointer click.
Header-control center hit tests had no misses; the header contained exactly one kill button.
No kill switch was toggled.

### Fault fixes and final checks

- **0.1 fixed:** DrawingLayer cleanup used an already removed chart, scheduling another internal
  frame. Shared lifecycle tracking now prevents any post-removal call, without swallowing
  unrelated errors. All three `ChartPanel.lifecycle.test.tsx` cases failed before the fix:
  "does not touch a removed chart when the screen is left (price chart, pane and drawings)",
  "schedules no draw on a chart that was removed while idle (leaving the chart after it settled)",
  and "survives a pane being switched off and on and the strict-mode remount that dev builds do".
  The first HMR walk exposed the additional idle-frame failure; a clean-load repeat across both
  markets at 1440 and 390 px recorded **zero page errors** when leaving charts.
- **0.2 fixed:** failed bot loads no longer leave permanent skeleton rows; connection-keyed
  results cannot display another connection's bots. Failing-first tests:
  "shows why the list could not load in the table instead of grey placeholder rows that never fill"
  and "never shows one connection's bots under another, and reads the new connection at once".
  The browser displayed five named stopped rows.
- **0.3 fixed in the frontend:** "names the missing route when the server does not know the address
  at all" and "says which route is missing and what to do, not just 'That item was not found.'"
  cover the real route error. "keeps the server's own words for an item that is really missing"
  preserves ordinary missing-item behavior.
- **0.4 fixed:** "wraps instead of overflowing and sits above the page so its buttons are never covered"
  and "keeps the user button whole and pushed to the end of its row at every width" pin the header
  contract. Actual pointer clicks and hit tests passed at 390, 869 and 1440 px in both markets.
- The narrow Connections fault was the implicit minimum of single-column grid tracks, including
  capability chips and long connection addresses. Zero-minimum grid tracks, wrapped chips and
  breakable definition values fix the cause. The new failing-first test is
  "lets the Connections grid shrink below its contents instead of overflowing the page panel".
  Final 390 px check: document 390 / 390, main panel 375 / 375, no overflowing connection
  descendants; Add broker, Diagnostics, Refresh now and Retry remained within the page.
- Final checks: lint rc 0, `tsc -b` rc 0, **98 Vitest files / 1034 tests passed**; Vite build
  succeeded. The build warns about the existing large application chunk (over 500 kB); no
  unrelated chunk-splitting change was made. Backend checks and bridge compile were not run:
  neither was changed.
- Colour inventory: **0 literals outside the two token blocks in styles.css**, **0 colour
  fallbacks**, and **0 hex/rgb/hsl literals in non-test TypeScript/TSX**. Permitted definitions:
  dark block starts at line 17 (17 occurrences, 15 distinct); Light starts at line 76
  (20 occurrences, 13 distinct); favicon has three approved neutral fills. Thus 40 colour
  literal occurrences remain in intentional definitions/assets, not screen styles.
  Seven token/responsive tests cover the exact palette, added literals, blue, fallbacks,
  self-hosted fonts, pill scrolling and Connections grids.
- Dark / Light switching was exercised: Light body `rgb(246, 246, 245)`, Dark restored
  `rgb(12, 12, 13)`, Urbanist in both. **Light is not yet designed.**
- India Tools now estimates charges from the existing rates using decimal text arithmetic:
  buy 100, sell 110, quantity 10 produced itemized totals 0.42 and 0.70, round trip 1.12;
  monetary cells computed JetBrains Mono. It takes units, not lots, and excludes exercise STT.

### Not verified / deviations

- Contract files visibly returned HTTP 404 for `GET /api/v1/fno/master`; the frontend now
  shows the missing route and Retry. The running server is suspected to be older than the
  checked-out backend; deployment provenance is not verified. No backend restart was performed.
- Real approval actions/expiry/new-arrival toast and market kill API mutations are exercised
  by mocked tests, not live trading actions in the browser. No trading switches were changed.
- Member/viewer authorization and legacy-address matrices were verified in Vitest, not through
  additional real-user logins. The owner walked the owner session.
- Live broker chart prices, new backtest/report runs, and trading actions were not submitted.
- The India calculator and Underlyings tab were added because the requested destinations did
  not exist as standalone screens. They reuse existing rates/decimal helpers and picker APIs.
- Paper-account kill controls remain available in Settings Risk limits through their existing
  account API; trading pages have only the current-market header kill control.
- Private canvas comparison is intentionally skipped by the owner, not a pending login.

## 8. C-1 / UX-2: one chart engine and one chart workspace (2026-12-09)

UX-2 is folded into C-1 (D122). Frontend only: nothing under `backend/` or `mt5/` changed. No new
chart types, timeframes, indicators or drawing tools.

### What is built

- **One engine.** `ChartPanel` is the only code that creates a lightweight-charts chart. The Forex
  sample chart's own engine (`fx/FxChart.tsx`) is deleted. The engine knows nothing about markets:
  data comes from one hook per market (India candles and live hub, MT5 store and history requests,
  Forex sample candles). The Forex sample chart gains drawings, older bars on scroll, replay keys
  and view keeping through the shared engine.
- **One workspace.** `components/chart/ChartWorkspace.tsx` is used by India, MT5 and the Forex
  sample. One-row toolbar: the market's lead (search, back, zone), the active pane's symbol and
  timeframe, then Indicators (a popover), Replay (opens the replay row), layout 1/2/4 with sync
  crosshair, Full screen, Open in new tab, and the side panel and bottom panel switches.
  - Right rail with tabs, one panel at a time, can be hidden: MT5 Trade / Watch / Info; India
    Watch / Info; Forex sample Info only.
  - Bottom dock with tabs, starts collapsed: MT5 Positions / Orders (with the app's orders log) /
    History / Bot decisions; India Positions / Orders from a chosen paper account (with "This
    instrument only"); Forex sample has no dock.
  - No permanent empty tabs: the India context rail (Positions and Notes placeholders) is deleted;
    chart signals moved to Info.
  - Layouts 1, 2 and 4 everywhere, each pane with its own instrument and timeframe, crosshair sync
    optional. Saved India layouts and saved MT5 layouts (one chart) load unchanged.
  - The MT5 risk form is no longer in the chart; the Trade tab shows the limits in use as one
    read-only line linking to Settings.
  - At 767 px and below the rail and dock open as full-width sheets and a pane switcher replaces
    the grid.
  - Panel state per market is kept in `localStorage` (`algo.chartWorkspace.v1.<market>`).
- **Speed.**
  1. The live last bar goes to the chart with `series.update()`; `setData` is used only when older
     bars arrive or an earlier bar changes.
  2. The chart is created once per pane; a change of instrument, timeframe or MT5 connection
     reuses it.
  3. India indicators are read again only when a new bar starts or the settings change, never on
     a price change inside a bar; oscillator pane series are kept and only re-fed when their
     values change.
  4. Merging bars merges only the overlapping window (no full re-sort). A series holds at most
     50,000 bars; at the cap the chart says so and stops loading older bars.
  5. The drawing layer redraws only on a view, drawings or size change (one frame per burst): no
     idle animation loop and no `JSON.stringify` per frame.
- **Theme and keys.** A theme change re-colours the open chart with `applyOptions`, no reload.
  Full screen from the toolbar button or F; Escape leaves; the toolbar stays usable. Chart keys
  (Left, Right, Space, Delete, Escape, F) work only while that chart has focus and never while
  typing in a field; the old window-wide key listeners are removed.
- **Styles.** Workspace rules use only the section 3.6 tokens with no `var()` fallbacks; 52
  unused rules from the three old chart layouts are removed.

### Checks

- `npm run lint`, `tsc -b`, `npm run build` pass. Vitest: 102 files / 1063 tests pass.
- New tests: `lib/chartData.test.ts` (diff to update or reset), `lib/chartKeys.test.ts`, the
  merge and cap tests in `lib/candles.test.ts`, `ChartPanel.updates.test.tsx` (update not setData
  on a tick, one chart across instrument and timeframe changes, oscillator series kept, theme
  re-colour, no idle frame), `chart/ChartWorkspace.test.tsx` (full screen, F and Escape, keys only
  while focused, rail and dock), India indicator reads per bar (`TradingScreen.test.tsx`), one MT5
  chart across symbol, timeframe and connection changes, and Forex sample older bars on scroll.

### Not verified / deviations

- **The VPS walk (Part E) was not done.** C-1 was built on the Mac, which has no MT5 terminal,
  broker session or app data. No chart was opened in a browser. The 1440 x 900 share (chart at
  least 70% wide and 60% tall), the 390 px no-sideways-scroll check, live ticks on the MT5
  forming bar, Trendline Breaker on screen, replay, drawings and crosshair sync in a real browser
  are all still to be walked on the VPS, read-only, in the section 7 style.
- Full screen is the workspace filling the window (CSS), not the browser Fullscreen API, so the
  browser's own bars stay.
- Escape leaves full screen from anywhere in the workspace (not only from the focused chart),
  except while typing in a field; inside an open Indicators popover the first Escape closes it.
- The MT5 saved layout keeps version 1; the new fields (count, active pane, panes, sync) are
  optional, so an old layout opens as one chart.
- Hard-coded colours outside the chart files were not recounted; that remains UX-4.

### C-1 browser check on the Mac (2026-12-09)

Run on the Mac with the project's Docker stack (database, backend) and Vite on the Mac, signed
in as the seed owner. No MT5 bridge and no broker session, so no live prices. Word descriptions
and page-script numbers; screenshots were only viewed, not saved.

| Check | Result |
|---|---|
| India chart, 1440 x 900 | Chart area 1120 x 582 px: **78% wide, 65% tall**. One banner. Rail Watch / Info, dock Positions / Orders, collapsed. No sideways scroll. |
| MT5 chart (bridge not checked in), 1440 x 900 | Before the fix 64% / 42%; after the fix **78% / 64%**. Rail Trade / Watch / Info, dock Positions / Orders / History / Bot decisions. |
| Forex sample chart, 1440 x 900 | After the fix **78% / 64%**, one full-width banner, rail Info only, no dock. |
| 390 px wide (India, MT5, sample) | Page scrollWidth = clientWidth = 390. Toolbar one row of 61 to 74 px that scrolls sideways. Rail and dock open as 390 x 844 sheets. |
| Toolbar | Indicators popover opens, Escape closes it; Replay row opens; Full screen fills 1440 x 900 and the button and Escape leave it; layout 4 gives four 524 x 253 panes. |
| Sample chart | Horizontal line placed and saved, selected and removed with Delete while the chart had focus. F and Escape toggle full screen. Replay from 25 Nov: Right arrow on the chart steps 77 to 78 bars; Right arrow in a select does nothing. |
| Theme | Setting `data-theme="light"` turns the chart background from (16, 16, 17) to (255, 255, 255) and back, with the same canvases (no new chart). |
| Idle frames | 8 animation frames in 5 s on an idle chart (data refreshes), not a 60-per-second loop. |

Faults found and fixed in this check:
- The drawing tools column was 269 px wide because the tool hint sat inside it. The hint is now
  each tool's tooltip (and stays readable to screen readers); the column is 49 px.
- At 390 px the toolbar wrapped into eight rows (379 px) and pushed the chart off screen; the
  instrument name was squeezed to 0 px. It is now one sideways-scrolling row.
- The Forex chart page sat in a centred 1243 px box under a heading, a description and the
  source switch, and did not stretch in height. Chart pages now use the full width and height;
  the broker chart has no visible page heading.
- The MT5 chart added a second banner when the bridge was offline; it is now a toolbar badge
  ("Bridge offline · stored bars"). An account whose type is not known yet showed "DEMO" in the
  toolbar and "NOT DEMO" in the source line; both now say only what is known.
- The sample chart showed three banners (shell, offline sample, synthetic prices). The synthetic
  warning is a toolbar badge with the sentence in the Info tab; the offline-sample line is a hint.
- Bid / Ask / Spread / Data cards wrapped their values ("SYNT HETIC") in the 320 px rail; they
  are compact now.

Still not verified (needs the VPS): live ticks on the MT5 forming bar, Trendline Breaker on
screen, replay and indicators on broker bars, MT5 drawings. On a phone the chart starts about
450 to 660 px down because the shell header is about 300 px tall at 390 px; that is UX-1 shell
work, not changed here.

## 9. UX-3: messages (2026-12-09)

Frontend only. The rule from section 3.3 is now enforced on every screen checked: one
full-width banner (the shell's), and everything else is a note in its panel, a badge, a toast
or help behind a "?".

- **New pieces:** `ui/InlineNote` (a one-line note as wide as its text, at most about 80
  characters a line, with an optional action and "?") and `ui/HelpTip` (a "?" button; help shows
  on hover, focus or click and closes with Escape; the text stays in the page and is linked with
  `aria-describedby`). `Badge` takes an optional `title`.
- **Second banners turned into notes:** charges source (Tools and Settings > Charges), the index
  warning and the "Sent." status on Signals, "not available yet" on the Forex backtest (its
  details behind "?"), "bots switched off" / not a demo account / kill switch on Bots, the bridge
  state on Forex Markets, and the MT5 and sample chart warnings (badges, above).
- **Help into tips:** the intro sentence under the heading of Account, AI assistant, Option
  chain, Journal, Daily summary, Backtests, Charges and margin, Users, Deployments and Signals
  (twice) is behind a "?" beside the heading (beside, not inside, so the heading's name stays
  short). Field hints stay under their fields: they are short and announced with the field.
- **Sweep after the change** (11 screens incl. the five that broke the rule): every screen shows
  exactly one full-width banner.
- **Checks:** lint, `tsc -b`, build pass; Vitest 103 files / 1066 tests (new `ui/notes.test.tsx`).

Not done / deviations:
- Toasts are still hosted by each screen (12 places) rather than one shared host; they already
  sit at the same fixed place, bottom right, so the user sees one style. A shared host is left
  for later.
- Safety sentences that must stay visible were left as text: the Forex simulation notice, the
  Connections "no orders are sent" line, the option-chain IV placeholder caveat.
- Long field hints in Settings > Risk limits (seven) and Strategy Studio were not changed.

## 10. UX-4: tokens and density (2026-12-09)

Frontend only (`styles.css`, one Telegram screen), built and checked on the Mac.

- **Phone header:** at 390 px the header was about 300 px tall, and the chart started 450 to 660 px
  down. It is now three short rows, 157 px on both markets and in Settings: brand mark, market,
  kill switch, bell and user menu; status chips in one row that scrolls sideways; the menu pills.
  The brand name and the clock are hidden on phones (the clock stays in the user menu). The India
  chart now starts at 317 px. A phone rule for the MT5 page's kill-switch panel (`width: 100%`) had
  also stretched the Forex kill switch in the header; the header one is excluded now.
- **Colours:** every colour literal in `styles.css` is a token definition (both themes); no
  literal colour or `var()` fallback in any `.ts`/`.tsx` file; every token used is defined.
- **Breakpoints:** 768 / 1280 / 1600 only (section 3.5). 560 and 900 became 767; 1100 became
  1279; `min-width: 1024` became 1280. The touch-size rule (40 px controls) now applies at
  phone width or to a coarse pointer, instead of every width under 1024, so laptops stay dense.
- **Scale:** font sizes are 12, 12.5, 13, 14, 16, 17, 20, 32 (KPI values) and 34 (section 3.6);
  radii 4, 8, 14 and round; gap, padding and margin 2, 4, 8, 12, 16, 24, 32 px, except the sign-in
  page's 40, 48 and 64 px layout gaps.
- **Fixed in passing:** the KPI card's narrow-card rule (20 px number under 150 px) never applied
  because a later 32 px rule beat it; it now comes after it. Settings > Connections > Telegram
  still had a second full-width banner ("the reader is off"); it is now a note with the server
  setting behind "?".
- **Removed unused rules:** `.live-banner`, `.paper-action`, `.shell-main`, and `.mt5-price` and
  `.nav-item` from selector lists (no code uses them).
- **Sweep, all 30 screens** (both markets and every Settings section) at 1440 x 900, 1024 x 768
  and 390 x 844: no sideways page scroll, nothing past the screen edge outside scroll areas,
  exactly one full-width banner on each.
- **Checks:** lint, `tsc -b`, build pass; Vitest 103 files / 1066 tests.

Not done: the light theme was not walked screen by screen after the spacing change (tokens are
shared, so only sizes changed).

## 11. UX-5: forms (2026-12-09)

Frontend only, built and checked on the Mac. No change to what any form sends, to any check, or
to the order path: the same requests with the same fields.

- **Step forms (`ui/StepForm`, `StepSummary`).** A numbered step list (any step can be opened,
  a tick marks a finished one), Back / Next, Cancel on every step, and a review step at the end
  with a summary of every choice ("Not chosen yet" for what is missing) and the create button.
  Hidden steps stay in the page, so nothing typed is lost.
  - **New bot (MT5):** Strategy and symbol → Size and mode → Limits and name → Review (summary,
    the server's checks and history needed, Create bot). The form is 211 px tall on its first step
    instead of one 12-field grid.
  - **New deployment (paper, including outside-signal deployments):** What to run → How it runs
    → Review (summary, the live-paper note, Deploy strategy).
  - **New strategy** is a single name field, so it is not split; the strategy editor is not a
    create form and is unchanged.
- **Order ticket (MT5):** side, order type, lots, price (limit and stop only) and the **stop
  loss** stay in view: the stop is required by the risk settings and travels with every opening
  order (docs/29 section 12), so it is never collapsed. Take profit and the "by price / by
  distance" choice for both stops are under a collapsed "Take profit and stop entry", which opens
  by itself while any of them is set; its title shows the take profit when there is one. The
  "orders not allowed" line is an inline note instead of a banner. The review step is unchanged.
- **Column chooser (`DataTable`).** A table with more than six data columns shows six by default
  and a "Columns (n hidden)" control listing every column with a checkbox; the choice is kept in
  this browser (`algo.tableColumns.v1.<table>`). The first column cannot be hidden. Control
  columns (actions, open, details, the watch star, journal notes) are `pinned`: always shown and
  not counted. Each screen marks which columns are `optional` (hidden first):

  | Table | Hidden by default |
  |---|---|
  | Bots | Strategy (symbol and timeframe now share one column) |
  | Broker symbols | Digits |
  | Daily summary | Gross, Costs, Max drawdown |
  | MT5 deal history | Entry, Commission, Swap, Ticket |
  | Entry rules tested (long, short) | Signals with no bot entry |
  | Forex backtest trades | Entry price, Exit price, Pips, Gross, Costs, Nights, Exit reason |
  | Journal | Entry, Exit, Gross, Costs (reason and notes stay) |
  | Paper open positions | Market value, Margin |
  | MT5 open positions | Price, TP, Swap, Opened, Ticket (SL stays) |
  | Paper orders | Reason (Details stays) |
  | MT5 orders log | SL, TP |
  | Outside signals | Bar IST |
  | MT5 pending orders | Placed, Expires, Ticket (SL stays) |
  | India backtest trade list | Entry, Exit, Reason, Gross, Charged, Blocked margin |
  | MT5 bot trades | In, Out, Swap, Commission |
  | Trendline Breaker trades | Line, Diff, Why |

- **Fixed in passing:** the Bots list and bot page had no page padding (content against the
  screen edge since UX-1); they now have 16 px like every other screen.
- **Browser check:** the bot steps and review (Create stays disabled until the server's checks
  pass; nothing was created) and the deployment drawer (Cancel closes it) at 1440 and 390 px: no
  sideways scroll, nothing past the edge; the step list scrolls inside itself on a phone; the
  column menu fits at 390 px. The 30-screen sweep at 1440 and 390 px is still clean (one banner,
  no sideways scroll, nothing past the edge).
- **Checks:** lint (0 warnings), `tsc -b`, build pass; Vitest 104 files / 1071 tests (new
  `ui/forms.test.tsx`, a bot step test, a ticket layout test; tests that read a hidden column now
  open it through the chooser with `ui/tableTestUtils.showColumn`).

Not verified: the order ticket in a browser (no MT5 bridge on the Mac, so no symbol to trade);
it is covered by the Vitest cases. The light theme was not walked.

## 12. UX-1b: Home (2026-12-09)

Built and checked on the Mac. A read-only summary route and one screen; nothing on Home places,
changes or cancels an order, and approvals are still decided only in the bell.

- **Route `GET /api/v1/home?market=india|forex[&connection_id=][&days=2..365]`**
  (`backend/app/home/service.py`, `app/api/home.py`). Signed-in users only; each user sees only
  their own accounts and connections (another user's connection id is a 404).
  - **India:** tiles (paper equity across the user's India paper accounts, closed today net of
    costs for the IST day, open positions, running deployments), the deployments (running or
    paused) and the curve.
  - **Forex:** the first MT5 connection (or the one asked for): balance, equity, today (equity
    against the UTC day's first balance), open positions and their open result, the bots, and the
    number of approvals still waiting (expired ones do not count).
- **How each curve is made (honest, from stored facts).**
  - India: at the end of each IST day, the money put in (deposit rows) plus the net of the trades
    closed by then; today's point is the live equity (open positions at the current price). The
    cash column is not used, because a buy takes the whole notional out of cash. An account's
    opening deposit counts from the start, since a deployment can replay bars from before the
    account existed.
  - MT5: walked back from the balance the bridge reports, taking away every stored deal after each
    UTC day's end (profit, swap, commission, deposits); today's point is the reported equity. No
    line is drawn before the first stored deal.
  - The line is the neutral text colour on a well-coloured area; only the change since the first
    point carries up or down colour. Each curve's "?" says how it is made.
- **Screen (`components/HomeScreen.tsx`).** A sentence (what runs, what is stopped by an error,
  what waits, and whether the MT5 bridge has checked in), four KPI tiles, the 30-day curve, the
  deployments or bots (eight shown, "Open" goes to Automation), the waiting approvals with their
  seconds left (Forex), and the watch list (India: the active list kept in this browser; Forex:
  the server watch list with bid and ask, read every 5 seconds). It refreshes every 15 seconds.
- **Menu:** Home is the first pill in both markets (`#/india/home`, `#/forex/home`) and each
  market opens on it; old addresses still work.
- **Browser check** at 1440, 1024 and 375 px on the local data (7 paper accounts, 9 deployments):
  no sideways scroll, nothing past the edge, every size on the type scale. Tiles go to two
  columns below 1280 px; a narrow tile keeps its amount on one line at 16 px. The Forex screen
  was checked with a connection that has never checked in (empty values, the bridge sentence).
- **Checks:** backend ruff, mypy and pytest (7 new tests in `tests/test_home.py`); frontend lint,
  `tsc -b`, Vitest 106 files / 1077 tests (new `lib/home.test.ts`, `HomeScreen.test.tsx`).

Not verified: Forex Home with a live bridge, balance, deals and bots (no bridge on the Mac); it is
covered by the backend tests. The light theme was not walked.

## 13. P-1: owner review polish (2026-12-12)

Owner said the screens looked plain, text sat in the corners and there were too many notices. Found on a sweep of 26 screens at 1440 px:

| Issue | Fix |
|---|---|
| `.shell-content` had no padding; most screens touched the window edge | One frame: padding 24/32/48 px, children up to 1440 px centred, 16 px on a phone; `.cw` and `.chart-page` stay full-bleed; per-page paddings removed |
| A full-width banner on every screen for "not connected" / "bridge has not checked in" | Those are header chips only (D129); banners stay for urgent states |
| Forex screens repeated "Account not reported yet", "Last seen Not yet", "Demo status unknown" | One waiting sentence until the bridge first checks in |
| A hint line under every field ("IST", "HH:MM IST", "Optional") | Hints of 16 characters or fewer without sentence punctuation show beside the label, still linked by `aria-describedby` (`lib/fieldHint.ts`) |
| "max notional 1000000.000000" in one long sentence | Risk limits as labelled, formatted values (`.limit-facts`) |
| "Forex market sessions" open on every strategy | Folded; opens when sessions are chosen or have an error |
| Flat cards, small uppercase corner labels on Strategies | Soft top light and hairline highlight on cards (tokens only); studio headings in sentence case |
| Home curve grey, labels in corners | Line takes `--up`/`--down` by direction, taller chart |
| "Checking your sign-in..." in the top-left corner | Centred |
| Phone: section tabs clipped, KPI numbers wrapped | Frame children never shrink; KPI number 22 px on a phone |

Check: no screen has text within 12 px of the left edge, and no screen scrolls sideways at 1440 or 375 px.

P-1b (same day, owner: "all start and end at the edge"): the header rows, the menu and the banners now share the page frame, so the logo, the owner chip, every banner and the content start and end on the same two lines. The margin grows with the window (`--frame-gutter: clamp(20px, 4vw, 64px)`, about 58 px at 1440 px, 16 px on a phone); content stays at most 1440 px wide, centred. Banners are rounded cards inside the frame instead of full-width strips.

P-1c (2026-12-12, owner: "check all, no issue on UI"): an in-page check ran over all 32 screens and tabs at 1440, 1024 and 375 px (sideways scroll, text at the window edge, controls spilling out of their box, overlapping items, field heights outside 40-48 px, clipped text), then each screen was looked at. Fixed: the Trendline Breaker report under Backtests showed the whole Bots header (now its own title, no bots notice, no Back button) and its form was ragged (even grid, symbol search over two columns, buttons on their own row); instrument rows were centred like buttons (now left to right), the Markets watchlist page sits in a card with a normal search field; Charges calculator in a card with four columns; an empty Home equity card no longer takes two rows; MT5 symbol search at field height; Deals and Bot results got titled cards like Orders log; market calendar fields at field height; tab rows wrap on a phone; header rows fade at the edge on a phone; help pop-ups move back inside the screen; the "?" stays a 20 px circle. Final run: 0 issues at all three widths, no console errors.

P-2 strategy builder (2026-12-16, owner: "strategy build is not easy ... unwanted indicators should be available only if I need them"). Causes: a new strategy opened with the first template's three indicators, the form could not add or remove an indicator, rules needed indicator ids typed into Left and Right, and every optional part was always open. Now: the editor starts blank (no indicators); indicators are added with "+ EMA" etc. and removed when no rule or ATR level uses them (the button says which rule does); ids are automatic (ema_20) and follow a period change together with the rules that use them; a rule is When / Condition / Compared to, picked from lists (prices, the added indicators, MACD outputs, or a number); compare and crossover share one condition list; "Also trade short" adds mirrored short rules (1.1); Trade options and More risk settings are folded unless in use; sizing and level methods have plain names; clicking a strategy opens its latest version. The rule document and the backend are unchanged. Helpers: `lib/strategyBuilder.ts` with tests.

P-3 Settings per market (2026-12-25, owner: "why does Forex show the Indian things ... India separate, Forex separate, no confusion"). Cause: Settings was one shared screen with no market in its address, so Forex showed Flattrade, Indian charges, paper limits and the NSE calendar, and India showed MT5. Now each market has its own Settings (`#/india/settings/...`, `#/forex/settings/...`), titled "India settings" or "Forex settings". India: Flattrade, Telegram, AI; paper risk limits; Charges and margin; alerts with the NSE calendar. Forex: MT5, Telegram, AI; MT5 risk limits; alerts. Users and Account are in both. Switching the market while Settings is open moves to the same section of the other market, or to its first section when that one does not exist there. Old `#/settings/...` addresses still open, on the market in use. The Flattrade login redirect and the "Review rates" banner always open India's Settings. Frontend only; 1140 tests pass.

P-4 Trendline Breaker on both charts (2026-12-25, owner: "available in both Indian and Forex ... set time ... remove line ... show all bars old to new"). The same panel is now on the Indian chart (side panel, Info) and the Forex chart. New options: From and To (IST), Show lines, Show markers, and an "All bars" button. The lines cover every loaded bar, oldest to newest (the 150-line limit is gone). Indian side is a chart overlay only. Details: `docs/29` section 14.4.
