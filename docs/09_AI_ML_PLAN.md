# 09 — AI / ML Research & Model-Lifecycle Plan

> **Rule:** AI is optional, added only where it gives measurable value. It never bypasses the deterministic risk engine. Build the trading foundation first (Phases 1–2) before any AI.

## 1. Prioritized AI Features

For each: problem, data, approach, evaluation, failure modes, value, phase.

### F1 — LLM Strategy Assistant  (HIGHEST value, lowest risk — Phase 3 first)
- **Problem:** turn a plain-English idea into a draft **DSL** strategy; explain why a signal fired; summarize/compare backtests; explain indicators.
- **Data:** platform docs, DSL schema, strategy/backtest results (no external training needed; use a hosted/local LLM via API).
- **Approach:** prompt an LLM to emit DSL JSON → runs through the **same validator** → human reviews/approves → versioned before deploy.
- **Evaluation:** % of generated DSL that validates; human acceptance rate; explanation correctness spot-checks.
- **Failure modes:** hallucinated nodes (caught by validator), wrong logic (caught by human review + backtest). Never auto-deploys.
- **Value:** large workflow speedup. **MVP? No — Phase 3.**

### F2 — Market-Regime Classification  (Phase 3, classical ML)
- **Problem:** label market as trend/range/high-vol to gate strategies.
- **Data:** historical OHLCV + engineered features (ATR, ADX, returns vol).
- **Approach:** scikit-learn / XGBoost classifier; output = regime label used as **one validated input** to rule strategies.
- **Evaluation:** out-of-sample accuracy; walk-forward; does it improve a baseline strategy's risk-adjusted return?
- **Failure modes:** regime drift, overfitting → drift monitoring + fallback to "no regime filter".
- **Value:** medium. **Research/Phase 3.**

### F3 — Signal Scoring / Volatility-Trend Estimation  (Phase 3+)
- **Problem:** score candidate signals or estimate volatility/trend state.
- **Approach:** regression/classification (sklearn/LightGBM); strictly a validated input, never an autonomous trader.
- **Evaluation:** out-of-sample + walk-forward; compare vs no-model baseline.

### F4 — Deep Learning Time-Series  (Research only, later)
- LSTM/GRU/transformer experiments; justify vs simpler baselines before any production use.

### F5 — Chart-Image / Computer Vision  (Research only, lowest priority)
- Pattern research on chart images; **must** be compared against structured market-data calculations; never replaces accurate structured data.

## 2. Model Lifecycle (when AI is introduced)

```
dataset+feature versioning → experiment tracking → model registry
→ train/eval separation → out-of-sample + walk-forward
→ versioned inference → drift & performance monitoring → safe fallback
```
- Tooling: MLflow (experiment tracking + registry) — introduced in Phase 3, not before.
- **Isolation:** training/inference run in workers, never inside the execution loop (see Architecture §5).
- **Fallback:** if a model is unavailable/unreliable, the strategy runs without it (rule-based still works).

## 3. Guardrails
- AI outputs are **uncertain inputs**; deterministic risk engine remains authoritative.
- Any AI-generated strategy change: validated → human-approved → versioned → backtested before deploy.
- Never imply AI guarantees profitability.

## 4. MVP Position
**No AI in Phase 1.** First AI = LLM strategy assistant in Phase 3, after data/strategy/backtest/paper/risk are reliable.
