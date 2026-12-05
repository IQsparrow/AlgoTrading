# 30 - UI review and fix plan

Status: structure proposed 2026-12-05; look and palette (section 3.6) approved by the owner 2026-12-06. Nothing in this document is built yet.

How this review was done: by reading the frontend code at commit `45490b2` (navigation, shell,
every screen's layout, the stylesheet). The app was **not** opened in a browser for this review,
because the Mac copy has no MT5 or broker data to show. Task UX-0 below closes that gap with
screenshots from the VPS before anything is changed.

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

A market switch at the top of the sidebar: **India** or **Forex**. The menu below it is the same
shape for both, so a screen is always found in the same place.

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

- The workspace stays inside the app shell. "Open in new tab" still works, with the sidebar folded.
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

A design canvas with two screens (Home and Chart workspace) shows this direction:
https://claude.ai/artifact/MjRmCk6ZuzVGtWhiKrFUfm. It is the owner's reference for look and feel;
it is a picture, not code to copy. If the owner approves it, it replaces the "Midnight" token values
in `docs/25` section 4 and changes 3.1 as noted below.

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
| UX-0 | Screenshot every screen at 1440 px and 390 px on the VPS (with data), saved under `docs/ui-audit/`, with a short note per screen. No code change. | Confirms this review against the real app and gives a before picture. |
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

- The sidebar shows at most 8 items at a time.
- Every chart screen is the same component; there is one toolbar, one right rail and one dock.
- On a 1440 x 900 screen the chart is at least 70% of the width and 60% of the height with the
  default layout.
- No screen shows more than one full-width banner in any state.
- `styles.css` has no hard-coded colour outside the token block, 5 font sizes, 6 spacing values
  and 3 breakpoints.
- Every screen works at 390 px wide without sideways scrolling.
- The before and after screenshots from UX-0 are in `docs/ui-audit/` for each task.
- All existing frontend tests still pass; tests that assert old menu names are updated with them.

## 6. Not decided yet

- Whether India and Forex should be a switch (proposed here) or two always-visible groups. The
  switch is cleaner; two groups show both markets at once.
- Whether the chart workspace should support two charts side by side. Not in this plan.
- A light theme. Not in this plan; the tokens make it possible later.
