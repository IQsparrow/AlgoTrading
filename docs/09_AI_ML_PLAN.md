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

## 5. Where AI adds value in this platform (updated 2026-11-27)

Rule that does not change: **AI proposes, deterministic code decides.** Every AI output is data that passes the same validator, backtest and risk engine as a human's. AI never places an order, never changes a risk limit, never runs inside the trading loop, and never sees a secret.

| # | Use | Value | Model class | Guardrail | Status |
|---|---|---|---|---|---|
| AI-1 | **Idea → strategy draft**: plain words → strategy DSL JSON | High: removes the JSON barrier | High-end reasoning model | Output must pass the DSL validator; validator errors are fed back for up to N repair turns; saved only as a new draft version the owner approves | **Built (D94)**; real-API check pending |
| AI-2 | **Explain a backtest / a trade / a signal** | High: turns numbers into decisions | Mid model | Reads only the stored result; every number quoted must come from the result (checked) | **Built (D94)**; real-API check pending |
| AI-3 | **Signal parsing**: Telegram or pasted text → structured signal (instrument, side, entry, stop, target) | High for signal followers | Fast model with a strict JSON schema | Low-confidence or ambiguous → rejected, not guessed; result enters the signal-source path and the risk engine; paper only | **Part built (D107)**: a Telegram message the keyword rules did not match → one of `ENTER_LONG`, `ENTER_SHORT`, `EXIT` or nothing, off by default per link. Instrument, entry, stop and target from the text are not built; real-API check pending |
| AI-9 | **Order flow in plain words**: a table of counted figures → observation, evidence for and against, uncertainty | Medium: explains what the screens show | Mid model | Only figures the app counted; every number, cited figure and claim is checked, and a failing answer is withheld; no forecast, no advice | **Built (D149)**; real-API check pending. The same check also reads a paper run: the report and the last 12 trades (phase 12, D151) |
| AI-4 | **Bot / trade-log reverse engineering**: trades (+ optional bot code) → hypothesized rules as DSL | High, hard | High-end reasoning model + deterministic search | Each hypothesis is backtested against the same period and scored on how well it reproduces the trades; only reproducing rules are kept | Later (A-13 plug point first) |
| AI-5 | **Daily review**: summary + risk events → what went wrong, what to check | Medium | Mid model | Read-only; clearly labelled as commentary | After AI-2 |
| AI-6 | **Broker onboarding**: API docs → integration draft | Medium, dev-time only | Coding agent (Copilot/Claude) | Conformance kit + no-orders tests must pass; real login by the owner | Prompt ready: `docs/24` §4 |
| AI-7 | **Instrument-master layout detection**: unknown file header → proposed column map | Low–medium | Fast model | Proposal only; a human confirms against a real file | Optional |
| AI-8 | Regime classification / signal scoring (F2, F3 above) | Research | Classical ML, not an LLM | Validated input to a strategy; walk-forward tested | Later |

Where AI is **not** used: pricing, Greeks, fills, costs, margin, risk checks, reconciliation, order decisions at run time. These stay deterministic and tested.

### AI framework (same plug-in idea as brokers)
- `app/ai/contract.py`: one provider contract (`complete(messages, schema?) -> text | JSON`), a registry, capability flags (JSON schema output, long context).
- Providers are connections like brokers: the API key is a secret field, encrypted at rest, per user; off until a key is added. No key in `.env` is required to run the platform.
- Every AI call is logged (who, use case, model, token counts, validator outcome) without the prompt's secrets; a monthly budget cap per user stops calls when reached.
- Prompts live in versioned files under `app/ai/prompts/`; an evaluation set per use case (for AI-1: ideas with expected DSL properties) runs offline in CI with a fake provider.
- Default models: a high-end model for AI-1 and AI-4, a mid or fast model for AI-2, AI-3, AI-5. The model is a setting per use case.
