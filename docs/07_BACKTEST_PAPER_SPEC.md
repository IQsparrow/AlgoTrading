# 07 — Backtesting & Paper-Trading Spec

## PART A — Backtesting Engine

### A.1 Goals
Honest, reproducible historical simulation with realistic Indian costs. A good backtest is **not** proof of future profitability — the engine must avoid misleading results.

### A.2 Event Replay (bar-by-bar)
```
for each bar t in [from, to]:
    visible_data = data[:t]            # no look-ahead
    indicators   = compute(visible_data)
    signal       = strategy.eval(visible_data, indicators)   # same engine as paper
    if signal: order_intent = size(signal, risk)
        if risk.check(order_intent): fills = fill_model(order_intent, bar_t_or_next_open)
            update positions, ledger, trades
mark-to-market open positions each bar → equity curve
```

### A.3 Fill Assumptions (explicit & configurable)
- Entry fill: **next bar open** (default) or current close (configurable); avoids using the signal bar's unknown future.
- Slippage: configurable (bps or ticks).
- Partial fills: optional (Phase 1b for illiquid/F&O).
- Market vs limit: limit fills only if price trades through level within the bar.

### A.4 Indian Cost Model (equity intraday/delivery)
Itemized, configurable, never hidden:
```
brokerage        = min(flat_or_pct, cap)          # e.g. ₹20 or 0.03% capped
STT              = rate * turnover (buy/sell side per segment)
exchange_txn     = rate * turnover (NSE/BSE)
GST              = 18% * (brokerage + exchange_txn)
SEBI_fee         = rate * turnover
stamp_duty       = rate * buy_turnover (state-based)
total_cost       = sum(above)        # all Decimal
```
Cost model is a versioned config (`cost_model_json`) stored on each run for reproducibility. F&O cost model added Phase 1b.

### A.5 Metrics
net_return, CAGR, max_drawdown, win_rate, profit_factor, expectancy, avg_win/avg_loss, payoff ratio, exposure, turnover, number_of_trades, Sharpe-like (per-period). Consistent definitions documented in code.

### A.6 Guardrails Against Misleading Results
- **Look-ahead:** enforced by visible_data slicing + next-bar fill.
- **Survivorship:** note delisted instruments (Phase 1b); document data limits.
- **Overfitting:** support out-of-sample split + (later) walk-forward + parameter sensitivity.
- **Bad data:** ingestion validation flags gaps/dupes; backtest refuses low-quality ranges.
- **Reproducibility:** pinned data snapshot + strategy version → identical rerun output (tested).

### A.7 Advanced (later): walk-forward, Monte Carlo on trade sequence, strategy/version comparison.

## PART B — Paper-Trading Engine

### B.1 Lifecycle
```
NEW ──► (risk check) ──► accepted ──► PARTIAL ──► FILLED
                     └─► REJECTED           └─► CANCELLED
lost/ambiguous response ─► UNKNOWN ─► reconcile (never blind retry)
```

### B.2 Fill Simulation
- Uses live or replayed candles; fills at modeled price (last/next tick or bar) + slippage.
- Same cost model as backtest for P&L consistency.
- Positions updated from executions; `cash_ledger` append-only; realized + unrealized P&L computed.

### B.3 Isolation & Concurrency (MVP-light)
- Each deployment has independent execution state.
- Account-level + global **kill switch** checked before every order.
- Duplicate-order prevention via `client_idempotency_key`.
- Phase 7 (later) adds full parallel multi-account scheduling/backpressure.

### B.4 Reconciliation & Recovery
- DB (executions + ledger) is the source of truth.
- On restart: rebuild positions/equity from executions; resume deployments in known state.
- No assumption that an "accepted" order filled — state transitions are event-driven via `order_events`.

### B.5 Safety
- PAPER badge always visible in UI; paper and (future) live state never mixed.
- Risk engine authoritative; AI (later) cannot bypass.

### B.6 Acceptance
- [ ] Backtest rerun on same snapshot+version = identical trades/metrics.
- [ ] Costs itemized and match cost model.
- [ ] Paper deployment produces orders→fills→positions→P&L.
- [ ] Kill switch halts new orders immediately.
- [ ] Restart reconstructs correct positions/P&L from the ledger.
