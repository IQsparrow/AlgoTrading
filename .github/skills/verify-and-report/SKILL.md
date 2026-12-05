---
name: verify-and-report
description: Run all checks and write the fixed-format task report. Use at the end of every task.
---
# Verify and report

Run and keep the last lines of output:

```bash
cd backend && ruff check . && mypy app && pytest -q
cd frontend && npm run lint && npx tsc -b && npm run test && npm run build
```
On the Windows VPS use the commands in the `vps-windows` skill. Run the **full** suites at the end, not only the files you touched. Say whether the Postgres-marked tests ran (they need `TEST_POSTGRES_URL`). If the bridge changed: the MetaEditor log line with 0 errors, 0 warnings.
If the schema changed: `alembic upgrade head`, `alembic downgrade -1`, `alembic upgrade head`, `alembic check`.

Report in exactly this format (short):

```text
TASK <ID>: <title> — DONE | PARTIAL | BLOCKED
Commit: <hash> <message>
Acceptance: <each criterion → met/not met + evidence (test name or observation)>
Checks: pytest <summary line> | ruff <result> | mypy <result> | lint rc | tsc rc | vitest <summary> | build rc | bridge compile <result or n/a>
Walk: <what was clicked and seen, with numbers> or "not done: <reason>"
Changed behaviour / decisions: <D-number or none>
Caveats: <bullets, plain and complete>
Not verified: <everything not run, not opened in a browser, not exercised on the real terminal or session>
Switches: <which were turned on for a walk, and proof they are off again, or n/a>
Secrets: <none shown, or which one appeared and must be rotated>
Needs owner: <decision or action, or none>
```

Rules: the first line of the report says the true state - a task with a walk still owed is PARTIAL, not DONE; never write "passed" or "clean" without the output; say "not run" when not run; list anything outside the spec that you changed.
