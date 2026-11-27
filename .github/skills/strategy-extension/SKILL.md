---
name: strategy-extension
description: Recipe for adding an indicator, DSL node or action to the strategy engine.
---
# Strategy extension

1. Read `docs/06_STRATEGY_DSL_SPEC.md` and decisions D33–D37.
2. Indicator: pure function in `backend/app/indicators/`, warm-up handled, `to` cutoff respected, test against known values.
3. DSL: bump the schema version; old versions stay valid and immutable. Update `dsl.py`, `validator.py` (path-addressed errors), `engine.py`, `templates.py`.
4. Same behaviour in backtest and paper (shared helpers); add a parity test.
5. No look-ahead test: change bars after the decision bar; signals before must not change.
6. UI: expose the field in Strategy Studio only if the task says so.
