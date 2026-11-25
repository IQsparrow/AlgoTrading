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
