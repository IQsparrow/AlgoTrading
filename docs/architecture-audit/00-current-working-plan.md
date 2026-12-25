## 00. Current working plan

### In progress now

| Stream | Where it stands | Next | Waiting on you |
|---|---|---|---|
| **Gold OrderFlow** (separate session, idle) | Phases 0–12 built, per `docs/BOARD.md` | Phase 13: QA, performance, deployment | Your go-ahead for phase 13; an AI key for the first real analyst answer |
| Gold long runs | 7-day run ends 29 December; first full recorded day to be checked | Check for unexplained gaps | Nothing |
| **Indian OrderFlow, Upstox** (separate session, working) | Phases 1 and 2 built (feed health and price ladder), tried on simulated prices only | First real session, 28 December at the earliest | Upstox analytics token (never paste it in chat) |
| Backtest fixes, drawing tools, sample copy | Done and tested in this session | Commit | Your say |
| Trendline Breaker vs TradingView | Not compared | A bar-by-bar comparison | A TradingView "Export chart data" CSV. I can no longer find the session that asked for it |

### Still open from the board

| Item | Blocked by |
|---|---|
| LP-03/04/05: broker diagnostics, clock fix, first 30-minute market run | Flattrade login in market hours |
| LP-00: NSE holiday list | You |
| Depth, tick recorder, order flow on the real feed; a real NSE end-of-day import | You, market hours |
| MT5 backtest walk (W-6); pending-order changes on the terminal | MT5 bridge connected |
| RA-01: fill `docs/00_VISION.md` (still blank) | Section 2 of your request answers much of it |

