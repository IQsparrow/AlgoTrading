---
name: verify-and-report
description: Run all checks and write the fixed-format task report. Use at the end of every task.
---
# Verify and report

Run and keep the last lines of output:

```bash
cd backend && ruff check . && pytest -q
cd frontend && npm run lint && npm run test && npm run build
```
If the schema changed: `alembic upgrade head`, `alembic downgrade -1`, `alembic upgrade head`, `alembic check`.

Report in exactly this format (short):

```text
TASK <ID>: <title> — DONE | PARTIAL | BLOCKED
Commit: <hash> <message>
Acceptance: <each criterion → met/not met + evidence (test name or observation)>
Checks: pytest <summary line> | ruff <result> | lint rc | vitest <summary> | build rc
Walk: <what was clicked and seen, with numbers> or "not done: <reason>"
Changed behaviour / decisions: <D-number or none>
Caveats: <bullets, plain and complete>
Needs owner: <decision or action, or none>
```

Rules: never write "passed" or "clean" without the output; say "not run" when not run; list anything outside the spec that you changed.
