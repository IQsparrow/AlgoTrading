# 28 — Partial exits and multi-leg option strategies (D111)

Status: **built for the Indian backtest only**, 2026-11-28. D101 deferred both features until they had a design; this is it.
Read with `docs/06` (rule document), `docs/07` Part A (backtest), `docs/19` (F&O), D99, D101, D108.
Code: `app/strategies/dsl.py`, `app/strategies/checks_v15.py`, `app/backtest/partial_exits.py`, `app/backtest/multileg.py`, `app/backtest/positions.py`, `app/options/multileg_run.py`.

## 1. Scope

| Path | Partial exits | Multi-leg options |
|---|---|---|
| Indian backtest (`/backtests`), equity, a specific futures contract, single option | runs | runs (on an index or stock underlying) |
| Continuous futures series (rollover) | refused, `BACKTEST_REFUSED` | refused |
| Parameter sweep | runs (the new fields cannot be swept) | runs |
| Paper engine, live-paper, Forex simulator | refused, `BACKTEST_ONLY_FEATURE` (422) | refused, same code |

Both features need rule-document version **`1.5`**. Documents at 1.0 to 1.4 are unchanged, and a run of one gives the same `result_sha256` as before (six hashes taken on commit `539ad50` are pinned in `tests/test_d111_hash_stability.py`). A 1.5 document may use everything earlier versions have. The paper and live engines were not changed apart from the refusal (one call at deployment creation and one at each step).

## 2. Partial exits

### 2.1 Rule document

```json
"risk": {
  "position_sizing": {"method": "fixed_qty", "value": "100"},
  "stop_loss": {"method": "percent", "value": "2"},
  "target": {"method": "rr", "value": "3"},
  "partial_exits": {
    "steps": [
      {"method": "rr", "value": "1", "close_percent": "50"},
      {"method": "rr", "value": "2", "close_percent": "25"}
    ],
    "move_stop_to_entry": true
  }
}
```

- 1 to 3 steps, nearest first. `method` is one of the target's methods: `rr` (multiples of the entry-to-stop distance), `percent` (of the entry fill), `points`, `atr` (ATR of the signal bar; needs an ATR indicator). With the single `option` selector only `percent` and `rr` are allowed, as for its target.
- `close_percent` is a share of the **original** quantity, above 0 and below 100. The shares must add up to **less than 100**, so a remainder always exists.
- Validation errors name the path: `risk.partial_exits.steps` (count, sum), `...steps[i].value` (not farther than the step before it, or not nearer than the target, when both use the same method), `...steps[i].method`, `...steps[i].close_percent`.

### 2.2 Replay rules

1. **Levels are fixed at the entry fill.** Long: `tick_up(fill + distance)`; short: `tick_down(fill - distance)`: the same rounding as the target. Nothing later than the decision is read.
2. **Quantity** = `floor(original quantity x close_percent / 100 / lot) x lot`. A step that rounds to **zero lots is skipped** and listed under `skipped` at the entry bar (`PARTIAL_EXIT: position N: step 2 (25%) skipped: ...`). A step is also skipped and listed when its level, after mixing methods, is not farther than the step before it or is at or beyond the target.
3. **Order inside a bar** (bars after the fill bar only): the **stop first**. If the bar touches the stop, the whole remaining quantity exits at the stop and no step fills on that bar. Otherwise every step the bar reached fills, nearest first, then the target is tested for the remainder.
4. **A step is a limit order**, filled like a target: at its level, or at the bar open when the bar opens beyond it. No slippage, as for targets today.
5. **`move_stop_to_entry`:** after the first step that fills, the stop moves to the entry price if that is tighter than the current stop (it never loosens a trailed stop). Like a trailed stop it is first tested on the **next** bar. An exit there is `stop at entry hit`; if the trailing stop moves it further, `trailing stop hit` as today.
6. **The remainder** leaves through the existing paths unchanged: target, stop, trailing stop, time exit, exit rules, MIS square-off, expiry.

### 2.3 Costs, margin, rows

- **Each partial close is its own trade row** (`exit_reason` `partial exit 1..3`), with its own exit costs from the existing cost model.
- The **entry costs** were charged once. Each partial row takes its share by quantity, item by item, rounded **down** to the paisa; the last row of the position keeps what is left. The rows' entry costs therefore add up to exactly what was charged. Blocked **margin** (futures, options, shorts) is released the same way.
- All rows of one position carry the same **`position`** number (1, 2, ... in entry order): in the report's trade row, in the stored trade's `costs_json`, and in the new report list `positions` (`position`, `rows`, `qty`, `entry_ts`, `exit_ts`, `exit_reason`, `gross_pnl`, `costs`, `net_pnl`). No table or column was added.
- `number_of_trades`, `win_rate`, `expectancy` and the other per-trade metrics **count rows**, not positions. `len(positions)` is the number of positions.

### 2.4 Worked example (equity, lot 1, no slippage)

Buy 100 at 100.00. Stop 2 % = 98.00, so 1R = 2.00. Steps at 1R (50 %) and 2R (25 %), target 3R = 106.00, `move_stop_to_entry`.

| Bar | What happens | Row | Gross | Entry cost share | Exit costs | Net |
|---|---|---|---|---|---|---|
| high 102.5, low 100.5 | step 1 at 102.00; stop moves 98 -> 100 | 50 @ 102.00, `partial exit 1` | 100.00 | 2.10 | 3.27 | 94.63 |
| high 104.2, low 101 | step 2 at 104.00 | 25 @ 104.00, `partial exit 2` | 100.00 | 1.04 | 1.66 | 97.30 |
| low 99.8 | stop at entry | 25 @ 100.00, `stop at entry hit` | 0.00 | 1.07 | 1.60 | -2.67 |

Entry costs charged once: 4.21 = 2.10 + 1.04 + 1.07. Net of the position: **189.26**, and final equity is exactly 1,000,000 + 189.26. With lots of 30 and 90 shares the same steps give 30 (45 rounded down) and a skipped step 2 (22.5 is zero lots).

## 3. Multi-leg option strategies

### 3.1 Rule document

```json
"options": [
  {"action": "BUY",  "right": "CE", "moneyness": "ATM",   "expiry": "CURRENT_WEEK", "ratio": 1},
  {"action": "SELL", "right": "CE", "moneyness": "ATM+2", "expiry": "CURRENT_WEEK", "ratio": 1}
],
"risk": {
  "position_sizing": {"method": "fixed_qty", "value": "50"},
  "stop_loss": {"method": "percent", "value": "40"},
  "target": {"method": "percent", "value": "60"}
}
```

- `options` holds **2 to 4 legs** and replaces the single `option` selector; using both is an error at `options`. `moneyness` and `expiry` use the selector's vocabulary; `ratio` is a whole number from 1 to 10 (default 1).
- Vertical spread: BUY ATM, SELL ATM+2 (same right). Straddle: CE ATM and PE ATM, same action. Strangle: CE ATM+n and PE ATM-n. Iron condor: SELL CE ATM+1, BUY CE ATM+3, SELL PE ATM-1, BUY PE ATM-3.
- Refused, with the path: different expiries on the legs (`options[i].expiry`; no calendar spreads yet), the same contract twice (`options[i]`), stop or target that is not `percent` or `points` (`risk.stop_loss.method`, `risk.target.method`), a trailing stop (`risk.trailing_stop.enabled`), short rules (`short_entry`: each leg says BUY or SELL itself), and partial exits (`risk.partial_exits`). A percent stop may exceed 100 (up to 1000) because it is measured on a credit.
- The run needs the underlying (an index or a stock with a known underlying), cost model `in_fno_v1`, an intraday timeframe and contract mode `specific`.

### 3.2 One number: the net premium

`net = sum over legs of (+1 for BUY, -1 for SELL) x ratio x leg premium`, per unit of the structure. At entry a positive net is a **net debit** (paid) and a negative one a **net credit** (received). The watched price is the debit's current value, or the credit's current **cost to close**. A zero net at entry is skipped (no level could be set).

| | Net debit (row side `BUY`, `structure` `NET_DEBIT`) | Net credit (row side `SELL`, `NET_CREDIT`) |
|---|---|---|
| Stop | value falls by percent or points of the debit: `tick_up(debit - d)` | cost to close rises by percent or points of the credit: `tick_down(credit + d)` |
| Target | value rises: `tick_up(debit + d)` | cost to close falls: `tick_down(credit - d)` |
| Row P&L | `(exit - entry) x qty` | `(entry - exit) x qty` |

One trade row per position: `qty` = lots x lot size, `entry_price` = the debit or credit, `exit_price` = its value or cost at exit. Its gross P&L, costs and net are **exactly the sum of its legs**, which are listed in the row (`legs`: action, right, strike, expiry, symbol, ratio, qty, entry and exit price, gross, itemised entry and exit costs, net, margin).

### 3.3 Entry, exit, expiry

- Contracts are chosen from the **decision bar's** close and date (as the single selector). **All legs fill at the next bar's open**, buys with slippage up, sells with slippage down. If the entry cannot be taken (lot, cash, expiry window, a leg priced at zero, a missing real candle) **no leg is entered**.
- **All legs exit together**: there is no legging in or out and no adjustment. Exit rules and the time exit fill every leg at the next open with slippage.
- Entries are blocked inside the no-entry window before expiry, as today. On the expiry day's last bar every leg **settles at intrinsic value** from the underlying close (reason `EXPIRY`); a long leg pays the exercise STT on its intrinsic value. Settlement is not a trade, so no slippage is applied to it.
- Sizing counts whole lots of the structure: `fixed_qty` (a lot multiple), the request's `lots`, `percent_capital` (of cash, divided by the capital one lot blocks) or `risk_per_trade` (cash at risk divided by the stop distance per lot); `max_risk_per_trade` caps the lots.

### 3.4 Testing stop and target inside a bar

The legs are only added together at moments where every leg has a price for the **same instant**. Stop and target are tested on bars after the fill bar, **the stop first**.

- **At the open:** if the bar opens at or beyond a level, every leg fills at its open price (a stop is then tagged `(gap through)`; a target fills at the better open).
- **Model premiums:** the net premium is then computed at the bar's underlying high, low and close and at every leg strike between low and high (a straddle is cheapest at its strike, so the strike must be looked at). When a level is reached at one of these points, the underlying price where the net premium **first** reaches the level is found by bisection from the open (to one tick of the underlying), and every leg fills at its model premium there. The fill is therefore the level, to within each leg's tick rounding, and always consistent across legs.
- **Real premiums:** only the bar's open and close are used. The highs and lows of different contracts' candles did not happen at the same moment, so they are never added. A touch inside a bar that is gone by the close is not seen: stated in the report (`multi_leg.level_test`).

### 3.5 Premium source, margin, costs

- **One premium source per run** (D108, D63), chosen before the first bar: REAL only when **every** leg has stored real candles in the range and the run is on the live index; otherwise the model prices every leg and `premium_source.reason` says why. In a real run an entry with a missing leg candle is skipped whole (`REAL_PREMIUM`), and a missing candle while a position is held refuses the run. The simulator itself refuses a mix of pricers.
- **Margin, no hedge benefit:** each short leg blocks the full short-option requirement of `in_fno_margin_v1` (premium + percent of underlying notional) and each long leg blocks its premium. The report says so (`multi_leg.margin`: rule `PER_LEG_NO_HEDGE_BENEFIT` and a note that this is **conservative**: a real broker blocks far less for a spread or a condor).
- **Costs** use `in_fno_v1` per leg and per order: each leg's entry and exit costs are itemised in the row; `buy_costs` / `sell_costs` of the row are the sums over the BUY and the SELL orders.

### 3.6 Worked examples (NIFTY, lot 50, 1 lot, no slippage, underlying 24,050 at the fill)

**Debit spread reaching its target.** BUY 24000 CE at 117.50, SELL 24100 CE at 67.50: net debit **50.00**. Stop 40 % = 30.00, target 40 % = 70.00. Blocked: 5,875 (long premium) + 123,625 (short leg: 3,375 premium + 10 % of 24,050 x 50) = 129,500. Later the underlying trades up to 24,090, where the legs are worth 147.50 and 77.50: net 70.00, target hit. Legs: +1,500.00 and -500.00; gross **+1,000.00** = (70 - 50) x 50; costs 107.35 (four orders); net **+892.65**; final equity 5,000,892.65.

**Credit spread hitting its stop.** SELL 24000 CE at 117.50, BUY 24100 CE at 67.50: net credit **50.00**. Stop 40 % of the credit: the cost to close rising to 70.00. Blocked: 126,125 (short leg) + 3,375 (long premium) = 129,500, although the most this spread can lose is 2,500: that is the conservative margin rule. At 24,090 the legs cost 147.50 and 77.50: cost to close 70.00, stop hit. Legs: -1,500.00 and +500.00; gross **-1,000.00** = (50 - 70) x 50; costs 106.87; net **-1,106.87**; final equity 4,998,893.13.

All three examples are tests (`test_partial_exits.py`, `test_multileg_options.py`).

## 4. Result and storage

Nothing existing changed; fields were added, and only for runs that use a 1.5 feature. Report: `trades[].position`, `trades[].structure`, `trades[].legs`, `positions`, `multi_leg` (`legs`, `margin`, `level_test`). Stored trade `costs_json`: `position`, `structure`, `legs`. A real multi-leg run adds `premium_legs` to `data_snapshot`. No migration.

## 5. Left for later

- **Paper engine and live paper** for both features: positions, ledger and reconciliation there are one leg per deployment (D101). Needs its own design: partial fills in the order model, a multi-leg position with a combined margin, restart recovery.
- **Legging** in or out, **adjustments** and rolls of a leg, calendar and diagonal spreads (different expiries), trailing stops and partial exits on a multi-leg position, `rr` targets on net premium.
- **Hedge margin benefit** (a SPAN-like spread margin) instead of the conservative per-leg rule.
- **Partial exits across a futures rollover**, and both features in the **Forex** simulator.
- Teaching the **AI drafting prompt** version 1.5, and **templates**: every template outside the `signals` category is shown to the AI as a worked example, so templates were not added in this task. Ready documents are in section 2.1 and 3.1.
- Intrabar testing of real multi-leg premiums needs tick or quote data; candles cannot give it.
