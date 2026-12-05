---
name: phase-closeout
description: "Checklist to close a phase: acceptance, fresh clone, walks, docs, tag."
---
# Phase close-out

1. Every phase task on `docs/BOARD.md` is Done with a commit hash.
2. Phase acceptance criteria (roadmap or phase plan) checked one by one with evidence.
3. Fresh clone under `$HOME` (not `$TMPDIR`), separate compose project name and ports, new DB volume: `/health`, backend pytest (with Postgres tests), frontend lint/test/build. Tear down with `down -v`.
4. Browser walks listed for the phase are done and written down.
5. `npm audit --omit=dev` and open lint/type debt recorded.
6. Docs: `CONTINUE_HERE.md` status, decision log, open caveats and deferred items listed.
7. Stop. The owner approves; then `git tag phase-<id>`.
