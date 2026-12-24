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
