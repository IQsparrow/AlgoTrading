# OrderFlow — architecture

Status: phases 1 and 2 built (the long run of phase 2 is under way). Approved by the owner on 2026-12-25.

## 1. Shape

```
Binance (public)   Mock (simulated)          <- MarketDataAdapter, one per venue
        \            /
         Collector                            reconnect, back off, measure delay
          |-- BookBuilder  (snapshot + changes + sequence check)
          |-- TradeFlow    (delta, CVD, missing ids)
          |-- Recorder     (raw events to files, minutes and faults to PostgreSQL)
          |-- Engines      (heatmap, footprint, ladder; later: profile, walls, FVG, structure)
          v
   REST and WebSocket  ->  React panel and canvas screens
```

It runs inside the existing backend process, on its event loop. One process owns the book, so readers always see a consistent state and need no lock. This suits one owner and one or two instruments. Section 9 says when to split it out.

## 2. Rules that hold everywhere

1. **A book is VALID or it is not shown.** One missing event drops the book and starts a new snapshot.
2. **Missing data is counted and shown**, never made up. Lost trades may be fetched from the exchange's own history and are then marked (D144).
3. **Simulated data is chosen by the owner and labelled.** A failed real feed stays failed. It never turns into simulated numbers.
4. **Source and instrument travel with every figure** (`binance_usdm:XAUUSDT`). Quantities of different venues are never added together.
5. **Prices are whole ticks and quantities whole lot steps** inside the engines, so sums are exact. They leave as text. Money stays `Decimal`.
6. Times are UTC milliseconds inside and IST on screen. The exchange time and the arrival time are both kept.
7. **The same engines serve live, replay and backtest.** They take events and a clock, never the wall time.
8. **OrderFlow gives observations and signals. It cannot place an order.** The risk engine decides.
9. Words stay modest: "large resting quantity", never "institution", "spoofing" or "iceberg".

## 3. Components

Built = in the proof of concept.

| Component | Job | State |
|---|---|---|
| MarketDataAdapter | One venue behind one contract (section 4) | Built: Binance, mock |
| ConnectionManager | Reconnect after 1, 2, 5, 10, 30 s; honour the venue's wait | Built, in `Collector.run` |
| InstrumentRegistry | Find gold perpetuals; keep tick, step, multiplier | Built: `registry.py`, read once an hour; recorded contracts in `of_instruments` |
| SnapshotLoader | Fetch a snapshot, at most every 2 s; renew it (section 5.1) | Built, in `Collector._snapshots` and `_refreshes` |
| OrderBookBuilder | Join snapshot and changes | Built: `book.py` |
| SequenceValidator | Check each event names the one before | Built, inside `BookBuilder` |
| TradeNormalizer | Venue trade to one common form | Built: `parse_trade` |
| MarketDataRecorder | Raw events to files, minutes and faults to the database, crash recovery, clean-up | Built: `recorder.py`, `files.py`, `packing.py` |
| History | Stored data back, with what is proven complete | Built: `history.py` |
| DataQualityMonitor | Status, faults with cause and end, delay, last event | Built: `quality.py`, `Collector.view`; stored while recording |
| DeltaEngine, CVDEngine | Buy minus sell per bar (1 s to 1 h), session, rolling and running CVD, large trades | Built: `flow.py` |
| HeatmapEngine | Resting quantity per second and price row, one hour in memory | Built: `heatmap.py`; stored while recording |
| FootprintEngine | Bought and sold volume per price in a bar, POC, imbalances; one day in memory | Built: `footprint.py`; stored while recording |
| DOMEngine | Ladder with traded quantity and imbalance | Built: `dom.py` |
| ReplayEngine | Recorded events through the same engines, on their own clock | Built: `recorded.py`, `replay.py`. It is a `Collector` whose events come from files |
| VolumeProfileEngine, VWAPEngine | POC, value area, VWAP, anchored VWAP, developing POC | Built: `profile.py`, sums over the footprint's minutes, from memory and the store |
| LiquidityWallEngine | Walls and their events | Built: `walls.py`, reads the heatmap's columns and the trades |
| FVGEngine, MarketStructureEngine | Gaps, swings, BOS, CHoCH, candidates | Built: `structure.py`, pure functions over finished bars |
| OrderFlowAPI | REST | Built: feed routes |
| OrderFlowWebSocket | Live channels | Built for heatmap, footprint and ladder: `stream.py`, `api/orderflow_ws.py` |
| StrategyIntegration | Rule document 1.7, checked at the end of each bar, live and in a replay | Built for analysis and alert: `app/strategies/orderflow.py` (what a rule may use), `marks.py`, `rules.py`, `strategy_alert.py` |
| AIAnalysisIntegration | A small table of figures to the existing AI service, and the check of its answer | Built: `summary.py` (the figures, read from the same rules engine), `app/ai/orderflow_analysis.py` (prompt and check), `api/orderflow_analysis.py` |
| PaperTradingIntegration | Signals to paper trading through the risk engine | Built: `paper.py` (the desk, pure and tick-driven, own USDT account), `signals.py` (the strategy's answer at the end of a bar), `runs.py` (live runs, restart, report), `backtest.py` (recorded time, own process), `api/orderflow_paper.py`; only `app/paper/risk.py` is shared with the INR engine |

Several of the named components are one class today. They are split when a second user of the part appears, not before.

## 4. Adapter contract

`connect`, `disconnect`, `get_instruments`, `fetch_snapshot`, `subscribe_depth`, `subscribe_trades`, `subscribe_candles`, `get_health_status`. Defined in `adapters/base.py`.

- An adapter raises `FeedError` (connection), `RateLimited` (with the wait) or `InvalidData` (a message that breaks the contract). It never returns a guess.
- `subscribe_candles` is not built (OF-104). Bars come from trades here.
- A new venue needs one adapter file and its own recorded sample messages in tests.

## 5. Book states

| State | Meaning | Prices shown |
|---|---|---|
| CONNECTING | Not connected yet | No |
| RESYNCING | Waiting for a snapshot that joins the stream | No |
| GAP_DETECTED | An event was missing, the book crossed, or the price left the known range; a new snapshot is on its way | No |
| VALID | Joined, unbroken, last change under 5 s ago | Yes |
| STALE | Unbroken, but no change for 5 s | Yes, marked "Not updating" |
| DISCONNECTED | The connection failed; the reason is shown | No |
| HISTORICAL, REPLAY | Recorded data | Yes, marked |

Only `usable = true` (VALID with both sides) may ever feed a signal.

### 5.1 The known range

A snapshot holds 1,000 levels a side: about 14 USD each way on a quiet day, less on a busy one. An order that rests further out and never changes is **not** in our book. An unbroken event chain does not reveal that. When the price moves there, levels would be missing while the book still said VALID. So:

- The book remembers the range its snapshot covered, and the screen shows it.
- When less than a quarter of a side is left, a new snapshot is fetched and swapped in without a pause.
- If the price leaves the range first, the book is dropped and rebuilt.
- Every ten minutes the same swap runs anyway. It compares our whole book with the exchange's inside the range both know. A difference is corrected, counted and listed.

### 5.2 Faults

Each fault is one entry with its cause, start, end and state (`open`, `repaired`, `lost`). An outage counts from the last good change, not from when it was noticed. The venue numbers its trades, so the next trade after an outage tells how many were missed (D141). If none were, nothing is marked. They are then asked for in the exchange's history, up to three times (D144). Until they are in, and if they never come, every bar and CVD they may belong to is marked incomplete. The last 500 are kept in memory.

### 5.3 Starting

The owner's Start and Stop are remembered in one `system_controls` row (`orderflow_feed`). A feed left running starts again with the server, with the same contract. If that contract is no longer offered, the feed says so and does not take another one. The recording switch is remembered in the same way (`orderflow_recording`); recordings a stopped server left open are closed before the feed starts.

## 6. Live screens (phase 4 onward)

- One WebSocket per live screen, up to 10 messages a second. Each reader keeps its own place in the engine's memory, so there is no queue and a slow browser costs the book nothing.
- A heatmap column is the book at the end of one second, in the exchange's time. It holds only the proven range, at most 2,500 ticks to each side. A second without a proven book has no column.
- The heatmap draws on a canvas from typed arrays, once per animation frame. Colour scales use percentiles, so one large order does not flatten the rest. A trade mark is one circle split by its bought and sold shares; zoomed out, seconds closer than 5 pixels share one. The palette has no blue.
- The footprint keeps volume per minute and tick for one day; longer bars and wider rows are sums of it. If the last eight bars span too many prices to read, the tab opens with a larger price row. A bar outside the prices shown is marked with an arrow.
- The ladder's rows stay where they are while the price moves; they are centred again when the middle is more than half way to an edge. Without a proven book or a connection it shows no quantities.
- Unknown areas (outside the snapshot, during a gap) have their own pattern and are not drawn as zero.
- Tabs appear in the OrderFlow menu as their phase lands: Overview, Heatmap, Footprint, DOM, Delta and CVD, Volume profile, Walls and gaps, Strategy check, Replay, AI analyst, Paper trading, Data health, Settings. No empty tabs.

## 7. Calculations

Let `b` and `s` be the volume traded by aggressive buyers and sellers, and `B(p)`, `A(p)` the resting bid and ask quantity at price `p`.

| # | Figure | Definition | Phase |
|---|---|---|---|
| 1 | Candle delta | `b - s` in the bar | 1, built |
| 2 | CVD | Running sum of delta since the start of the feed | 1, built |
| 3 | Session CVD | CVD reset at 00:00 UTC (the venue's day) | 3, built |
| 4 | Rolling CVD | Sum of delta over the last N minutes | 3, built |
| 5 | Delta % | `100 (b - s) / (b + s)`; none without volume | 1, built |
| 6–8 | Bid×ask, volume and delta footprint | `s(p) × b(p)`, `b(p) + s(p)`, `b(p) - s(p)` per price row | 5, built |
| 9 | POC | Row with the most volume; a tie goes to the row nearest the middle of the range, then the lower | 5, built |
| 10 | Developing POC | POC of the day's profile (from 00:00 UTC) up to the end of each bar | 8, built |
| 11–12 | VAH, VAL | Grow from the POC, adding the next traded row above or below, whichever holds more, until 70% of volume is inside. Equal rows: the nearer, then the upper | 8, built |
| 13–15 | Fixed, visible and session profile | Volume per row over the chosen, visible or day range | 8, built |
| 16–17 | VWAP, anchored VWAP | `Σ price × qty / Σ qty` from the session start or the anchor | 8, built |
| 18–19 | Buy, sell imbalance | `b(p) ≥ r × s(p)` or the reverse, with a minimum volume; `r` = 3 | 5, built |
| 20 | Diagonal imbalance | `b(p)` against `s(p - 1 row)`, and `s(p)` against `b(p + 1 row)`; a row without a trade counts as zero, and nothing is compared past the bar's highest and lowest row | 5, built |
| 21 | Stacked imbalance | Three or more diagonal imbalances of one side in a row | 5, built |
| 22 | DOM imbalance | `(ΣB - ΣA) / (ΣB + ΣA)` over the best N levels; none when the book is not proven that far | 5, built |
| 23–24 | Spread, mid | `ask - bid`, `(ask + bid) / 2` | 1, built |
| 25 | Liquidity concentration | Share of the resting quantity within N ticks that sits in the largest row | 9, built |
| 26 | Withdrawal | Fall in resting quantity at a price beyond what traded there | 9, built |
| 27 | Replenishment | Rise in resting quantity within T seconds of a trade that took some | 9, built |
| 28 | Persistence | Time a level stayed above the wall threshold | 9, built |
| 29 | Wall migration | A wall ends and one of similar size (±25%) appears within K ticks on the same side within T seconds | 9, built |
| 30 | Wall distance | Ticks from the mid | 9, built |
| 31 | Wall score | 0 to 100: size (40 at four times the threshold), persistence (30 at 5 minutes) and distance (30 at the price, 0 at 500 ticks); the parts are shown | 9, built |
| 32 | Large trades | Quantity above the 99th percentile of the 2,000 trades before it; none in the first 50 | 3, built |
| 33–34 | Fair value gap and its state | Bar 1 high below bar 3 low (or the mirror), with no trade missing in the three bars; open, partly filled, filled | 9, built |
| 35 | Swing high, low | A high above the N traded bars on each side (of equal highs the first); known only N bars later | 9, built |
| 36–37 | BOS, CHoCH | Close beyond the last swing with the trend, or against it | 9, built |
| 38 | Price/CVD divergence candidate | New price extreme without a new CVD extreme at matched swings | 9, built |
| 39 | Absorption candidate | A row of 10 ticks with more aggressive volume of one side than 99% of the rows of the 60 bars before, and a price that goes less than 20 ticks further by the end of the next bar | 9, built |
| 40 | Spot/perpetual basis | Perpetual mid minus a spot reference of the same moment; needs a verified spot source | After a spot source exists |

A figure that needs later bars (35 to 39) is stamped with the time it became **known**, not the time it happened. Signals and backtests use the known time.

## 8. Walls

A wall starts when the quantity at a price passes a rolling percentile of nearby levels and stays for a minimum time. Built with: the 99th percentile of the levels within 500 ticks on that side, averaged over 60 seconds; 5 seconds; it ends below half the threshold. A change of 25% makes an event.

The book is read once a second, one second late, so that the trades of that second have arrived. The book's message can follow a trade in the next second, so traded quantity waits one second for its fall. What comes back within 10 seconds of a trade, up to what it took, is a replenishment. While trades or the book are missing, a fall stays unexplained; if the trades are fetched later, it is put right. A wall has moved when one that was withdrawn is followed within 5 seconds by one within 100 ticks and 25% of its size.

Events: `WALL_CREATED`, `_UPDATED`, `_REDUCED`, `_WITHDRAWN`, `_REPLENISHED`, `_MIGRATED`, `_EXPIRED`. Reduced by trades and withdrawn without trades are told apart by matching trades at that price. Aggregated depth cannot show who placed an order or whether orders are hidden, so the screen does not say so.

## 8a. Rules on order flow (phase 10)

- One rule language: a strategy is written in the existing builder, and `Strategy check` reads the saved version.
- A rule is checked when a bar ends. The footprint's minutes give the trades. The book and the walls are noted at the end of each minute the feed has proven (`marks.py`, one day in memory), because the book itself is not kept.
- What a rule sees is what was known at the end of that bar. A figure that becomes known later (a swing, a gap) counts for the bar in which it became known.
- Missing trades, an unproven book or too few earlier bars make a figure "not known", with the reason. A rule on it is not met, never guessed.
- Live and replay use the same code and give the same answer for the same bar. Live, the book's figures begin with the server's start; a replay has them for the whole recording.
- The day of VWAP, POC, value area and CVD begins at 00:00 UTC. The VWAP *indicator* keeps its own day, from 00:00 IST, as on the charts.
- One version can be watched. An alert is raised at the bar in which entry rules (long or short) come to hold, not at each bar while they hold, and never for the bars before the start or for a replay.
- Nothing here opens a position. Stops, targets and sizes are not used.

## 9. Limits of this design

| Limit | Sign | Then |
|---|---|---|
| One Python process | Collector above 30% of a core, or API answers above 200 ms | Move the collector to its own process that publishes through Redis |
| Two backend workers would run two collectors | More than one uvicorn worker | Same split; until then one worker is a requirement |
| A backend restart leaves a hole of some seconds | – | The feed starts again by itself; the CVD starts from zero, which the screen says |

## 10. Safety

- The feed uses public data only: no key, no account, no order code in the module.
- `POST` routes need the owner. `ORDERFLOW_ENABLED=false` refuses a start.
- Venue text is parsed into numbers and never shown as markup or sent to an AI model.
- Failed requests back off. A rate-limit answer is obeyed.
