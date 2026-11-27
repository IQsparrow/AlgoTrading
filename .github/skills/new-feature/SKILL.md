---
name: new-feature
description: Step-by-step recipe for adding any new feature end to end (spec, backend, frontend, tests, walk, docs). Use for every new feature request.
---
# New feature

1. **Spec**: confirm a task spec exists (template in `docs/21` §4). No spec → run the `planner` agent first.
2. **Find what exists**: search for similar code and decisions. Reuse helpers; do not duplicate.
3. **Schema** (if needed): `db-migration` skill.
4. **Backend**: pure logic first with unit tests, then service, then route (`api-endpoint` skill).
5. **Frontend**: API client + types, then component (`ui-component` skill).
6. **Invariants**: add a test for each one the feature touches (look-ahead, Decimal, risk authority, paper/live, reproducibility).
7. **Walk**: use the feature in the browser once; note what you clicked and saw.
8. **Docs**: decision log if a decision was made; `docs/BOARD.md` status.
9. **Report**: `verify-and-report` skill. One commit per task.
