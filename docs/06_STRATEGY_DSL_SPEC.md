# 06 — Visual Strategy Builder & Safe DSL

## 1. Principle

The visual builder (React Flow) produces a **versioned, validated JSON DSL**. The backend never executes user-supplied Python/JS/arbitrary code. The rule-evaluation engine interprets only known, whitelisted node types.

## 2. DSL Structure (v1)

```json
{
  "dsl_schema_version": "1.0",
  "meta": { "name": "EMA Cross + RSI", "market": "IN" },
  "context": {
    "instrument_ref": "selector | explicit_id",
    "timeframe": "15m",
    "session_filter": { "start": "09:15", "end": "15:30", "tz": "Asia/Kolkata" },
    "date_filter": { "from": null, "to": null }
  },
  "indicators": [
    { "id": "ema9",  "type": "EMA", "params": { "period": 9,  "source": "close" } },
    { "id": "ema21", "type": "EMA", "params": { "period": 21, "source": "close" } },
    { "id": "rsi14", "type": "RSI", "params": { "period": 14, "source": "close" } }
  ],
  "entry": {
    "op": "AND",
    "conditions": [
      { "type": "crossover", "left": "ema9", "right": "ema21", "direction": "above" },
      { "type": "compare", "left": "rsi14", "cmp": ">", "right": { "const": 50 } }
    ]
  },
  "exit": {
    "op": "OR",
    "conditions": [
      { "type": "crossover", "left": "ema9", "right": "ema21", "direction": "below" }
    ]
  },
  "risk": {
    "position_sizing": { "method": "fixed_qty | percent_capital | risk_per_trade",
                         "value": "1" },
    "stop_loss":   { "type": "percent | atr | points", "value": "1.5" },
    "target":      { "type": "percent | atr | points | rr", "value": "3" },
    "trailing_stop": { "enabled": false, "type": "percent | atr", "value": "1" },
    "max_risk_per_trade": "500",
    "max_daily_loss": "2000"
  }
}
```

## 3. Node Catalog (MVP)

| Category | Node types |
|----------|------------|
| Context | `instrument`, `timeframe`, `session_filter`, `date_filter` |
| Inputs | `price` (open/high/low/close/volume), `indicator` (EMA, SMA, RSI, MACD, ATR, VWAP) |
| Logic | `compare` (`>`, `<`, `>=`, `<=`, `==`, `cross`), `crossover` (above/below), `threshold` |
| Groups | `AND`, `OR` condition groups (nestable) |
| Actions | `entry`, `exit` |
| Risk | `stop_loss`, `target`, `trailing_stop`, `position_sizing` |
| Meta | `annotation`, `notification` |

## 4. Validation Rules

The validator (Pydantic + custom checks) rejects a DSL unless:
1. `dsl_schema_version` is supported.
2. Every `indicator.type` is in the whitelist; params within allowed ranges.
3. Every condition reference (`left`/`right`) resolves to a defined indicator id, a price source, or a constant.
4. `entry` and `exit` present and well-formed (AND/OR trees, depth-limited).
5. Risk block present; position sizing + stop defined (safety).
6. No unknown keys (strict schema).
7. Numeric fields parse as Decimal within bounds.

Output: `{ valid: true }` or `{ valid: false, errors: [{path, message}] }`.

## 5. Rule-Evaluation Engine

- Pure interpreter over the DSL tree. Inputs: aligned candle + precomputed indicator series at bar `t` (and `t-1` for crossovers).
- **No look-ahead:** at bar `t`, only data up to and including `t` is visible.
- Produces per-bar `signal ∈ {ENTER_LONG, EXIT, NONE}` (shorting added later for F&O).
- Deterministic and side-effect free — same inputs → same signals. Used identically by backtest and paper engines.

## 6. Versioning

- Saving a strategy change creates a **new immutable `strategy_version`** (version_int++).
- Deployments/backtests always reference a specific version → full reproducibility.
- The visual graph (node positions) is stored alongside DSL for UI reconstruction but is not part of evaluation.
- Version `1.5` (D111) adds `risk.partial_exits` and the `options` list of option legs, for the Indian backtest only; the paper, live-paper and Forex paths refuse them. Rules, examples and refusals: `docs/28_MULTILEG_AND_PARTIAL_EXITS.md`.
- Version `1.7` (D148) adds one condition node, `orderflow`, for figures from the order flow of a gold perpetual. It stands inside the same groups as `compare` and `crossover`. Only the OrderFlow module checks it (analysis, alert, and from phase 12 its own paper runs and backtests on recorded data, D151); the ordinary backtest, sweep, paper, live paper, bots and chart signals refuse it. Documents of older versions keep their text and hash. Node, figures and limits: `docs/orderflow/API_DESIGN.md` section 4.

## 7. Safety Boundaries

- No `eval`, no dynamic imports, no user code paths.
- Any future "advanced/custom" extension must run sandboxed + permission-gated (out of MVP scope).
- AI-generated DSL (Phase 3) goes through the **same validator** and must be human-approved before deploy.
