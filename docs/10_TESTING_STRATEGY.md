# 10 — Testing & Acceptance Strategy

## 1. Test Pyramid

```
     E2E (Playwright)        few — key user flows
   Integration (Pytest)      medium — module interactions, DB
 Unit (Pytest / Vitest)      many — pure logic, indicators, DSL, risk, cost model
```

## 2. What to Test by Module

| Module | Test type | Key cases |
|--------|-----------|-----------|
| core (money/time) | unit | Decimal rounding, UTC↔IST, no float leakage |
| data | unit + integration | ingest, validation (gaps/dupes/out-of-range), candle query correctness |
| indicators | unit | EMA/SMA/RSI/MACD/ATR/VWAP vs known reference values; edge (short series, NaNs) |
| strategy DSL | unit | validator accepts valid / rejects invalid; unknown keys; range bounds |
| rule-eval engine | unit | crossover above/below at t vs t-1; **no look-ahead**; deterministic |
| backtest | integration | reproducibility (same snapshot+version → identical output); cost itemization; next-bar fill |
| risk | unit + property | each limit boundary; deny-on-indeterminate; kill switch blocks |
| paper | integration | order lifecycle transitions; reconciliation after restart; idempotency dup-prevention |
| api | integration | auth, validation errors, mode-safety (no paper/live mix) |
| frontend | unit (Vitest) + E2E | strategy studio save, chart render, backtest report, paper terminal, kill switch |

## 3. Critical Invariants (must have dedicated tests)
- **No look-ahead** in rule-eval + backtest.
- **Reproducible backtest** (pinned snapshot + version).
- **Decimal everywhere** in money paths (lint/test that forbids float in money).
- **Risk engine authoritative** — no order reaches paper/live without passing risk.
- **Idempotency** — duplicate order intent creates no duplicate side effects.
- **Reconciliation** — restart rebuilds exact positions/P&L from ledger.
- **Kill switch** — blocks new orders instantly.

## 4. Acceptance Gates per Milestone
Each milestone's acceptance criteria (see `02_ROADMAP.md`) must have automated tests passing in CI before the milestone is "done".

## 5. CI (GitHub Actions)
```
on: [push, pull_request]
jobs:
  backend:  ruff + mypy + pytest (coverage)
  frontend: eslint + vitest + build
  e2e:      playwright (key flows) — can be nightly if slow
  security: secret-scan (gitleaks), dependency audit
```

## 6. Test Data
- Small fixed OHLCV fixtures with hand-computed indicator values.
- A pinned historical snapshot for reproducibility tests.
- Synthetic edge cases: gaps, holidays, single-bar, flat markets.

## 7. Definition of Done (feature)
- [ ] Unit tests for pure logic.
- [ ] Integration test for cross-module behavior.
- [ ] Invariant tests where applicable.
- [ ] CI green (lint, type, test).
- [ ] Docs updated (spec + decision log if a decision changed).
