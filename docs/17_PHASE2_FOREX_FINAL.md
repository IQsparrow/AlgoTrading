# 17 — Phase 2 (FINAL): Global Forex — Simulation Only

> **Superseded in part (D112, 2026-11-28).** The owner wants Forex connected to a broker through MT5, like the Indian side. See `docs/29_MT5_BRIDGE.md`. What this document built (maths, costs, sessions, backtest, screens) stays in use; "no broker" and "simulation only" no longer describe the direction.

This is the **clear, final plan** for Phase 2. Forex reuses the Phase 1 engines (data → indicators → strategy DSL → backtest → paper → risk → chart/replay) and adds only Forex-specific pieces. **Simulation/paper only — no real-money Forex** (any real-money Forex requires separate legal/regulatory/provider review and is out of scope).

## 1. Goal

Research, backtest, and paper-trade global currency pairs with realistic bid/ask spread, pip/lot math, and Forex sessions — in the same platform, under a separate `global-sim` market domain.

## 2. What is reused (no rebuild)

| Capability | Reuse from Phase 1 |
|------------|--------------------|
| Candle API, charts, bar replay | docs/05, docs/16 |
| Indicators (EMA/SMA/RSI/MACD/ATR/VWAP) | docs/—/indicators module |
| Strategy DSL + rule-eval engine | docs/06 |
| Backtest event replay + metrics | docs/07 Part A |
| Paper engine (lifecycle/fill/ledger/reconcile/kill-switch) | docs/07 Part B |
| Risk engine (authoritative) | docs/08 |
| Accounts, journal, analytics | docs/01, docs/04 |

## 3. What is Forex-specific (new, additive)

### 3.1 Instrument domain
- `market='FX'`, `segment='FX_PAIR'`. Pairs like EURUSD, GBPUSD, USDJPY, USDINR.
- Pair metadata: base/quote currency, **pip size** (0.0001; 0.01 for JPY pairs), **lot sizes** (standard 100k, mini 10k, micro 1k), min tick, quote precision.

### 3.2 Bid/Ask & spread model
- Forex data is quoted bid/ask. Candles stored with spread context; charts can show bid/ask.
- Fill model uses **bid for sell / ask for buy** + configurable spread/slippage (spread-aware, unlike equity single-price default).

### 3.3 Pip/lot/position-size math
- Position sizing in lots; pip value depends on pair + account currency.
- P&L = pips × pip_value × lots (Decimal). Convert to account base currency when quote currency differs.

### 3.4 Forex sessions & calendar
- 24×5 market; sessions Sydney/Tokyo/London/NY with overlaps.
- Session filter nodes in DSL support Forex sessions; no single daily close like Indian equities.
- Weekend gap handling (Fri close → Mon open) in backtest/replay.

### 3.5 Forex cost model
- Spread is the primary cost (no STT/stamp). Optional commission per lot, swap/rollover (overnight) optional for multi-day backtests.
- Versioned `cost_model_json` like Phase 1, with Forex fields.

## 4. Data (free first, per your preference)
- Start with free/sample Forex historical CSV (e.g., exported daily/intraday pairs).
- Adapter pattern identical to Phase 1 → swap to a paid Forex feed later with no engine changes.
- Corporate actions N/A; instead handle **weekend gaps** and **rollover**.

## 5. UI
- Separate **Forex workspace** (distinct from Indian) sharing nav + components.
- Clear `GLOBAL-SIM` badge (parallel to PAPER badge) so Forex sim is never confused with Indian paper/live.
- Same chart + bar-replay + strategy studio + backtest report + paper terminal, parameterized for Forex.

## 6. Milestones (Phase 2, ordered)

| Step | Deliverable | Acceptance |
|------|-------------|------------|
| **P2.1** | FX instrument domain + pair master + free CSV ingest | Pairs load; candles queryable; bid/ask stored — **done (D104)** |
| **P2.2** | Spread-aware charts + bar replay for FX | FX chart renders bid/ask — **done**; bar replay on the Forex chart — **done** (B-24b) |
| **P2.3** | Pip/lot/position-size + FX cost model | Position math correct (tested); costs = spread(+commission/swap) — **done (D104)** |
| **P2.4** | FX sessions + weekend-gap handling | Session filters work; gaps handled in backtest/replay — **done (D105)** |
| **P2.5** | FX backtest + paper (reusing engines) | Backtest reproducible — **done (D105)**. Paper sim — **dropped by the owner (D105)**: a broker demo account covers it |
| **P2.6** | Forex workspace UI + GLOBAL-SIM separation | Forex isolated from Indian; badge always visible — **done** |

## 7. Guardrails (Forex)
- **Simulation/paper only** — no real-money execution path exists in Phase 2.
- Same risk engine authority; FX-specific checks: max lots, spread-abnormality, session/weekend guards.
- `global-sim` state strictly separated from Indian paper/live in UI + API + data.
- Decimal math for all pip/lot/currency-conversion values.

## 8. Explicitly out of Phase 2
- Real-money Forex execution (needs separate legal/regulatory/provider/product review).
- Forex options / exotics.
- Broker connectivity for Forex.

## 9. Phase 2 Definition of Done
- [ ] Can ingest + chart + replay a set of FX pairs (bid/ask, sessions, weekend gaps).
- [x] Pip/lot/position-size + currency conversion verified by tests.
- [x] FX backtest reproducible with spread-based costs itemized.
- [ ] ~~FX paper sim produces correct orders/fills/positions/P&L in account base currency.~~ Dropped (D105).
- [x] Forex workspace fully isolated from Indian domain with GLOBAL-SIM badge.
