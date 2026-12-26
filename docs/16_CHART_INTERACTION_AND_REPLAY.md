# 16 — Chart Interaction & Replay (TradingView-style)

You asked for the ability to move through past data **backward and forward** (candle-by-candle replay), like TradingView's "Bar Replay". This doc specs that feature set. It reuses the existing candle API + the backtest/strategy engines — it is a **UI + playback layer**, not a new engine.

## 1. Feature Set

### 1.1 Navigation (always available)
- **Pan** left/right (scroll back into history, forward to latest).
- **Zoom** in/out (change visible bar count); mouse wheel + buttons.
- **Scrubber / timeline** to jump to any date/time.
- **Crosshair** with OHLCV + time tooltip.
- **Timeframe switch** (1m/3m/5m/15m/30m/60m/1D) keeping the same anchor time.
- **Go to date** input (jump to a specific bar).

### 1.2 Bar Replay (the "candle reverse/forward" feature)
- Pick a **start bar** on the chart → chart hides all future bars (no look-ahead while replaying).
- **Step forward** (+1 bar), **Step backward** (−1 bar).
- **Play / Pause** auto-advance at a chosen speed (0.25×–10×, or "bars per second").
- **Jump** forward/back N bars.
- **Reset** to a chosen anchor.
- Indicators recompute **only on visible (past) data** at each step → honest, no-look-ahead visualization.

### 1.3 Replay + Strategy (ties into the engine)
- While replaying, optionally run the selected **strategy's rule-eval** on the visible window and show **entry/exit markers** as they would have fired bar-by-bar.
- Optional: a **manual practice mode** — place simulated paper orders at the current replay bar to practice/learn (uses the same fill + cost model as paper engine, flagged `mode=replay-practice`, fully isolated from real paper accounts).
- "Explain this bar" hook (Phase 3 LLM) can later describe why a signal fired at the current replay bar.

## 2. Architecture (reuse, don't duplicate)

```
Frontend (Lightweight Charts)
  ReplayController (state: anchorTs, cursorTs, speed, playing)
     │ requests windows
     ▼
GET /candles  (existing)  ──► returns bars ≤ cursorTs only during replay
GET /indicators (existing) ──► computed on visible window
(optional) strategy eval endpoint ──► markers for visible window
```

- **Client-driven replay (default):** frontend already holds the loaded series; stepping just advances a `cursorIndex` and re-slices locally → instant, no extra calls. Prefetch more history when panning near the edge.
- **Server-assisted (large ranges):** when the series is too large to hold client-side, request windowed pages (`from/to/limit/cursor`) — pagination already in the API spec.
- **No-look-ahead guarantee:** during replay, indicator/strategy computation uses only `bars[0..cursorIndex]`, matching the backtest engine's visibility rule (docs/07 A.2). Same guarantee, reused.

## 3. API additions (small)

```
# existing GET /candles already supports from/to/limit/cursor — enough for replay windows.
# optional helper for strategy markers during replay:
POST /replay/markers
  { strategy_version_id, instrument_id, timeframe, from, to_cursor }
  → [{ ts, type: 'ENTER_LONG'|'EXIT', reason }]
  (pure rule-eval over visible window; no orders placed)

# optional practice order during replay (isolated):
POST /replay/practice-order
  { instrument_id, side, qty, at_cursor_ts, client_idempotency_key }
  → simulated fill using replay-practice ledger (separate from paper accounts)
```

No DB schema change needed for basic replay. Practice mode uses a dedicated `mode='replay-practice'` tag on orders/ledger so it never mixes with paper/live.

## 4. Frontend components
- `ReplayController` (play/pause/step/speed/jump/reset state).
- `ReplayToolbar` (buttons + speed selector + go-to-date).
- `ChartCanvas` (Lightweight Charts wrapper; draws candles, indicator overlays, markers).
- Keyboard shortcuts: `→`/`←` step, `space` play/pause, `Shift+→` jump.

## 5. Milestone placement
- **Basic navigation (pan/zoom/crosshair/timeframe/go-to-date):** part of **M2** (charts).
- **Bar Replay (step/play/pause/speed) + no-look-ahead visible compute:** **M3–M4** (after indicators + rule-eval exist, so markers can render).
- **Replay practice orders (isolated):** **M6** (reuses paper fill/cost model).
- **"Explain this bar" LLM hook:** Phase 3.

## 6. Acceptance
- [ ] Pan/zoom/crosshair/timeframe/go-to-date work smoothly.
- [ ] Bar Replay steps forward/back 1 bar; play/pause at selectable speed.
- [ ] During replay, future bars are hidden and indicators compute only on visible bars (no look-ahead — tested).
- [ ] Strategy markers render bar-by-bar over the visible window.
- [ ] Replay practice orders are isolated from real paper accounts (mode tag enforced).

## 7. C-2: every timeframe, chart types and price scales (2026-12-25, D131)

Goal: the chart offers the timeframes and chart styles of a professional Indian trading terminal, on the bars we already store.

**Timeframes.** Code grammar: `Nm` (N = 1 to 375 minutes), `1d`, `1w`, `1mo`, `3mo`, `6mo`, `12mo`. Labels show hours when N divides by 60 (`120m` reads "2H").
- Built in: 1m, 2m, 3m, 4m, 5m, 10m, 15m, 25m, 30m, 45m, 75m, 125m, 1H, 2H, 3H, 4H, 1D, 1W, 1M, 3M, 6M, 12M. Seconds timeframes (5s, 15s, 30s) are not offered: we store no tick history.
- Custom: any N minutes (1 to 375) or N hours (1 to 6).
- Favourites: a star pins a timeframe to the toolbar's quick row; the rest sit under a "more" menu. Stored per browser.

**How derived bars are made (backend).** Stored timeframes (1m, 3m, 5m, 15m, 30m, 60m, 1d) are read as before. Any other is built on read from the largest stored timeframe that divides it, with no new table:
- Intraday buckets start at 09:15 IST each day and never cross a day; the last bucket of the day may be shorter (75m: 09:15, 10:30, 11:45, 13:00, 14:15).
- 1w groups daily bars by IST week (Monday start); 1mo, 3mo, 6mo and 12mo by IST calendar month, quarter (Jan, Apr, Jul, Oct), half year and year. The bar time is the first trading day in the group.
- Open = first, close = last, high/low = extremes, volume summed, open interest = last, quality flags joined. Decimal throughout.
- The time axis shows the date on a tick that starts a new day and the time only inside a day.
- At the older edge of a page, a bucket that may be cut off is dropped, so paging never shows a short bar.
- Same for `/candles`, `/live/candles` and `/indicators` (indicators run on the derived bars). Strategy signals, backtests and paper trading keep the stored timeframes only.

**Chart types (frontend, display only).** Candles, hollow candles, Heikin Ashi, OHLC bars, line, area, baseline. Heikin Ashi is computed from the loaded bars; the legend shows the real prices with an "HA candles" tag, so nobody reads a Heikin Ashi value as a traded price. Fills, backtests and indicators always use real prices.

**Price scale.** Normal, logarithmic, percent; and invert. Per pane, kept with the layout.

**Not in C-2 (needs tick or trade data):** order flow (footprint, delta, point of control, value area), session volume profile, time and sales, price ladder; Renko, Kagi and point-and-figure.

Acceptance:
- [ ] Every built-in and custom timeframe loads bars, pages back, polls live, and shows indicators.
- [ ] A 75m and a 125m day has the bucket starts above; a 1w bar holds that week's daily bars only.
- [ ] Chart type and scale change without reloading data; Heikin Ashi never reaches a backtest or fill.
- [ ] Lint, types, all tests and the build pass; checked in a browser at 1440 and 390 px.

## 8. C-3: market heatmap, movers and volume profile (2026-12-25, D132)

Goal: the market overview a trading terminal gives (heatmap, top movers) and a volume profile on the chart, with no paid data. Order flow, footprint and market depth need recorded ticks or depth from the live feed and come later (C-4, C-5).

**Data: the NSE end-of-day file (bhavcopy).** The owner downloads NSE's free CM UDiFF bhavcopy (nseindia.com > All Reports > Equities > "CM - UDiFF Common Bhavcopy Final", a .zip holding one .csv) and imports it on Markets > Heatmap. Nothing is fetched from nseindia.com by the app (as D54).
- Read with a fixed column map (`CM_UDIFF_BHAVCOPY`); a file whose header lacks a column is refused, never guessed. Stock rows only (`FinInstrmTp` STK), series EQ and BE.
- One trading date per file. Importing a date again replaces that date. Accepted: .csv, or .zip with one .csv; at most 20 MB unpacked.
- Stored in `market_snapshots` (one row per date, symbol and series: open, high, low, close, previous close, volume, turnover, trades; Decimal). Matched to our NSE EQ instrument by symbol when one exists. Snapshots never become chart bars, so no chart series mixes sources (D63).

**Heatmap and movers.** `GET /market/heatmap?universe=fno|all|watchlist` reads the latest imported date (or `date=`).
- Change = close minus previous close, both from the file, so one file is enough.
- During market hours a tile uses a fresh live quote instead when the feed has one for that stock with the feed's previous close; the tile then says "live". The heatmap opens no new feed subscriptions.
- Universes: F&O stocks (underlyings of the stock futures in the scrip master), all NSE stocks in the file, or one watchlist.
- Tiles are sized by turnover and coloured by % change in steps (0.5, 1, 2, 3 %), green up, red down, neutral grey near zero. Click opens the stock on the chart. Advances, declines and unchanged are counted.
- A tile gets about 1,300 square pixels on average: a small box (a phone) shows only the largest stocks by turnover and says how many; the mover lists still cover the whole universe.
- Movers: top gainers, top losers and most active by turnover, over the whole universe.

**Volume profile (chart, display only).** A switch in the chart style menu. Volume per price over the bars on screen, in 24 rows, drawn on the right of the price pane: the row with the most volume (point of control) and the value area (the rows around it holding 70 % of the volume) are marked. It is an estimate from bars: each bar's volume is spread evenly over its high-low range. Not used by strategies or backtests.

Acceptance:
- [ ] A real NSE CM UDiFF file imports (owner, pending: the column map is from NSE's UDiFF format and has not met a real file yet); a file with a missing column, two dates or a non-CSV member is refused with the reason (tested).
- [ ] Heatmap and movers show the imported date for each universe; changes add up from close and previous close.
- [ ] Volume profile follows scrolling and zooming; point of control and value area are correct on a worked example.
- [ ] Lint, types, all tests and the build pass; checked in a browser at 1440 and 390 px.

## 9. C-4: market depth (2026-12-25, D133)

Goal: the order book of one instrument (five best bids and asks), as a trading terminal shows it, from the broker session the owner already has. No paid data.

**Source.** Flattrade streams five levels per side on a depth subscription (`{"t":"d"}`; acknowledgement `dk`, updates `df`; docs/20 section 2.3). Its REST quote (`GetQuotes`) carries the same five levels and is the fallback.
- The quote book keeps, per instrument: five bids and five asks (price, quantity, number of orders), total bid and ask quantity (`tbq`, `tsq`) and the last trade's size (`ltq`). A zero price means "no level" and is stored as none. A partial update changes only the fields it names.
- At most `LIVE_MAX_DEPTH_SUBSCRIPTIONS` (5) books stream at once: the ones looked at last. An older book is stopped with `ud`; its quotes keep streaming.
- When the stream has sent no levels within `FEED_STALE_SECONDS`, the route asks for one REST quote, at most once every 5 seconds per book.
- An index has no order book and is refused. Market data only: nothing here can place an order (D75).

**Route.** `GET /market/depth/{instrument_id}` returns the levels, the totals, the last price and a state: `live` (levels arrived within the stale limit), `stale` (a book that stopped updating: market closed or feed away) or `empty` (no book at all), with the reason in words (feed not started, not logged in).

**Screen.** Markets > Depth and flow, left panel: a ladder (orders, quantity, bid | ask, quantity, orders) with a bar behind each quantity as wide as its share of the largest quantity shown, the total quantity waiting to buy and to sell with one balance bar, and the state. Refreshes every 1.5 seconds while the page is visible. An empty book shows its reason, never an empty table.

Acceptance:
- [ ] Five levels are read from a depth frame and from the REST quote; a partial update keeps the other levels (tested).
- [ ] Only the books looked at last stream; an older one is stopped and its quotes keep streaming (tested).
- [ ] The screen says why there is no book (feed off, not logged in, index) instead of an empty table.
- [ ] Checked against the real feed in market hours (owner session; pending: the field names `bo1..5`, `so1..5`, `tbq`, `tsq`, `ltq` are from the broker's documentation and have not met a live frame yet).

## 10. C-5: tick recorder and order flow (2026-12-25, D134)

Goal: order flow (buy and sell volume, delta, footprint) as a trading terminal shows it. The broker gives no trade-by-trade history, so the app records what the feed sends, for the instruments the owner chooses, and builds order flow from that. No paid data.

**Recorder.** Runs with the live feed (`LIVE_FEED_ENABLED` or the live runner), inside the cash session only (09:15 to 15:30 IST on a trading day).
- The owner picks the instruments on Markets > Depth and flow (at most `TICK_MAX_RECORDINGS`, 10). An index cannot be recorded; an instrument needs a broker token. The recorder holds a quote subscription for each.
- The feed sends updates, not every trade. Each time an instrument's day volume grows, the growth is one stored print: time (when the update arrived, UTC), last price, quantity (the growth), side, and the best bid and ask that stood before the update.
- Side is an estimate: at or above the ask before it = buy; at or below the bid before it = sell; between them, a price above the last print = buy, below = sell, equal = the last print's side; `N` when nothing is known yet.
- The first update after start, a volume that fell (a new day) and the first update after 60 seconds without any frame (feed away) only set the starting volume: no print is stored for volume whose time is unknown.
- Prints are written every 2 seconds to `market_ticks` (migration 0027); the list of recorded instruments is `tick_recordings`. Stopping a recording keeps its prints. Prints never become chart bars (D63): candles keep their one source.
- Once a day the recorder deletes prints from before the IST day `TICK_KEEP_DAYS` days ago (30; 0 keeps them all, D136). It only runs with the feed, so nothing is deleted while the feed is off.
- The screen says how long prints are kept, and warns when some instruments could not be subscribed (the feed's subscription limit) or the last write failed. A failed write keeps the prints for the next try.
- No function in `app/live` is named for an order (the safety test of D75 still holds); the recorder only reads quotes.

**Order flow.** `GET /market/orderflow/{instrument_id}?date=&bucket=` reads one IST day of prints (the latest by default).
- Bars of 1, 3, 5, 15, 30 or 60 minutes from 09:15 IST: open, high, low, close, buy and sell volume, delta (buy minus sell), the running delta of the day, total volume.
- Footprint: per bar, buy and sell volume at each price row, and the row with the most volume (POC). Day profile: the same per price row over the whole day.
- Price rows are the smallest step of 1, 2 or 5 (times ten) ticks that keeps the day's range within 40 rows.
- Prints of unknown side count in volume and on neither side. The latest 60 prints are listed (the tape).

**Screen.** Markets > Depth and flow, right panel: recording state with the owner's start and stop button, the day's totals, a chart (delta of each bar; the running delta below), the bars as a table (pick a bar), the footprint of the picked bar, the day profile, the tape, and one line saying that buy and sell are estimates and how. Below both panels: the recorded instruments with today's print count. Refreshes every 5 seconds.

Acceptance:
- [ ] A volume rise is stored as one print against the bid and ask before it; a gap, a new day and anything outside the session store nothing (tested).
- [ ] Delta, running delta, footprint, profile and tape add up on a worked example (tested).
- [ ] Only the owner starts or stops a recording; the cap and the index rule are enforced (tested).
- [ ] Recorded on the real feed for one session and compared with the exchange's day volume (owner session; pending).
- [ ] Lint, types, all tests and the build pass; checked in a browser at 1440 and 375 px.

## 11. C-6: the drawing tool rail (2026-12-25, D135)

Owner request: the drawing toolbar of the charting apps, with Long and Short position. One rail for the Indian chart, the MT5 chart and the Forex sample chart. Our own icons and drawing code.

| Group | Tools | Placed by |
|---|---|---|
| Cursor | Select and move | click; drag a drawing, or one of its dots |
| Lines | trend line, ray, extended line, horizontal line, horizontal ray, vertical line, parallel channel | drag, click, or three clicks (channel) |
| Fibonacci | retracement, trend-based extension | drag, or three clicks |
| Patterns | XABCD, ABCD, head and shoulders | one click a point, with leg ratios |
| Positions | Long, Short | one click on the entry price |
| Brush and shapes | brush, rectangle | press and drag |
| Text, symbols | text note, ten symbols | click |
| Measure | price change, percent, bars, time | drag; not saved |
| Zoom in | fill the chart with the dragged bars | drag; double-click the time scale to reset |

Below them: magnet, lock, hide, delete selected, remove all (asks first). With the magnet on, a new point or a dragged dot sticks to the nearest open, high, low or close within 30 pixels. Locked drawings cannot be selected or moved.

- **Long and Short position:** starts with the target twice as far as the stop. Entry, target, stop and right edge have their own dot; the target stays on the winning side. The labels show prices, points, percent, reward to risk, and what later bars did: the first bar that touched the stop or the target (a bar that touched both counts as the stop), otherwise the open points at the last bar. Only loaded bars are read, so a replay never looks ahead. It is a drawing: it places no order and no paper trade.
- In replay, drawings still stop at the cursor, except a position entered at or before it: its box is shown whole, because the space to the right holds no bars. A position clicked to the right of the cursor starts at the cursor. A position placed near the right edge scrolls the chart along to make room, and new data keeps that room: the chart follows the newest bar only once that bar leaves the view or sits in its left quarter. On screens under 1000 px high the rail has two columns.
- Drawings stay in the browser per instrument and timeframe, as before. Older saved drawings still load. Prices keep up to five decimals (currency pairs).

## 12. C-7: more drawing tools, a look for each drawing, undo (2026-12-26, D156)

Owner request: "all lines, boxes" as on the charting apps. Same rail, same storage, same three charts (Indian, MT5, Forex sample). Our own icons and drawing code.

| Group | Added tools | Placed by |
|---|---|---|
| Lines | info line (change, percent, bars, time on the line), trend angle, cross line, arrow, pitchfork | drag; click (cross line); three clicks (pitchfork: pivot, then the two ends of the swing) |
| Fibonacci and Gann | Fibonacci fan, Fibonacci time zones, Gann fan (1/8 to 8/1, the 1/1 through the second point) | drag |
| Positions and ranges | price range, date range, date and price range (saved, unlike Measure) | drag |
| Brush and shapes | highlighter, circle, ellipse, triangle, path | drag; three clicks (triangle); a click a corner, then a double-click or a click on the last corner (path, at most 30 corners) |
| Text and notes | callout (a pointer and boxed words), price label | drag then type; click |

- **Style bar.** While one drawing is selected, a bar over the chart sets its colour, line width (1 to 4 px) and line style (solid, dashed, dotted), and copies or deletes it. Colours are the five named colours of the theme (default, grey, green, red, amber), so a drawing follows light and dark and no new colour value enters the app. The look is saved with the drawing; a value the app does not know drops that drawing on load, like any other bad item.
- **Undo and redo.** Ctrl or Cmd with Z, and with Shift+Z or Y, while the chart has focus; also two buttons on the rail. Up to 50 steps for a chart, forgotten when the chart shows another instrument or timeframe, or when another chart saves the same list.
- **Stay in drawing mode.** A pin on the rail: the tool stays picked after each drawing, until Escape or another tool. Zoom and Measure still act once.
- **The rail** is one column at every desktop height (lower buttons on a short screen; it scrolls if it still does not fit) and one row that scrolls sideways on a phone. Delete moved from the rail to the style bar; the Delete key works as before.
- A trend angle is the angle of the line on the screen, so it changes with the zoom. A copy is placed three bars later and 0.2 percent lower.
- **Not built:** regression channel, Fibonacci circles and arcs, Gann box, Elliott waves, curves and arcs, anchored VWAP, a free colour picker, text size, a fill switch, a list of all drawings, templates, sync between browsers. Drawings are still kept in this browser only.

## 12. C-7: more drawing tools, a look for each drawing, undo (2026-12-26, D156)

Owner request: "all lines, boxes" as on the charting apps. Same rail, same storage, same three charts (Indian, MT5, Forex sample). Our own icons and drawing code.

| Group | Added tools | Placed by |
|---|---|---|
| Lines | info line (change, percent, bars, time on the line), trend angle, cross line, arrow, pitchfork | drag; click (cross line); three clicks (pitchfork: pivot, then the two ends of the swing) |
| Fibonacci and Gann | Fibonacci fan, Fibonacci time zones, Gann fan (1/8 to 8/1, the 1/1 through the second point) | drag |
| Positions and ranges | price range, date range, date and price range (saved, unlike Measure) | drag |
| Brush and shapes | highlighter, circle, ellipse, triangle, path | drag; three clicks (triangle); a click a corner, then a double-click or a click on the last corner (path, at most 30 corners) |
| Text and notes | callout (a pointer and boxed words), price label | drag then type; click |

- **Style bar.** While one drawing is selected, a bar over the chart sets its colour, line width (1 to 4 px) and line style (solid, dashed, dotted), and copies or deletes it. Colours are the five named colours of the theme (default, grey, green, red, amber), so a drawing follows light and dark and no new colour value enters the app. The look is saved with the drawing; a value the app does not know drops that drawing on load, like any other bad item.
- **Undo and redo.** Ctrl or Cmd with Z, and with Shift+Z or Y, while the chart has focus; also two buttons on the rail. Up to 50 steps for a chart, forgotten when the chart shows another instrument or timeframe, or when another chart saves the same list.
- **Stay in drawing mode.** A pin on the rail: the tool stays picked after each drawing, until Escape or another tool. Zoom and Measure still act once.
- **The rail** is one column at every desktop height (lower buttons on a short screen; it scrolls if it still does not fit) and one row that scrolls sideways on a phone. Delete moved from the rail to the style bar; the Delete key works as before.
- A trend angle is the angle of the line on the screen, so it changes with the zoom. A copy is placed three bars later and 0.2 percent lower.
- **Not built:** regression channel, Fibonacci circles and arcs, Gann box, Elliott waves, curves and arcs, anchored VWAP, a free colour picker, text size, a fill switch, a list of all drawings, templates, sync between browsers. Drawings are still kept in this browser only.
