# 23 — Repository Maintenance Plan

Goal: the repo stays small, tidy and runnable from a fresh clone. Anyone (or any AI tool) can find things in one place.

## 1. Where things live (one home for each thing)

| Thing | Home | Not allowed |
|---|---|---|
| Rules for AI tools | `AGENTS.md` only | Copies of the rules in tool files (they only point to `AGENTS.md`) |
| Owner's requirements | `docs/00_VISION.md` | Requirements that exist only in a chat |
| Current tasks | `docs/BOARD.md` | Task lists in other files |
| Current status (short) | `CONTINUE_HERE.md` (≤ 60 lines) | Round-by-round detail (goes to `docs/HISTORY.md`) |
| Decisions | `docs/11_DECISION_LOG.md` | Decisions buried in reports |
| Specs and plans | `docs/NN_NAME.md`, listed in `docs/00_README.md` | Unlisted docs; new `.md` files in the repo root |
| Backend code / tests / scripts | `backend/app`, `backend/tests`, `backend/scripts` | One-off scripts left behind; scripts outside `scripts/` |
| Frontend code | `frontend/src/{api,components,lib}` | Logic in components that belongs in `lib/` |
| Local data, secrets | `data/`, `.env` (both ignored by git) | Real data files or keys in git |

Repo root holds only: `README.md`, `AGENTS.md`, `CLAUDE.md`, `CONTINUE_HERE.md`, `Makefile`, config dotfiles, and the top-level folders.

## 2. Rules for every change

1. `git status` is clean after each task: every new file is either committed or ignored on purpose.
2. Commit only your own files with explicit paths. Conventional messages: `feat|fix|test|docs|chore|refactor(scope): what`.
3. No dead code: remove unused functions, files, imports and dependencies in the same change that made them unused. No commented-out code.
4. No temporary files in git: scratch scripts, debug output, screenshots, exported CSVs, `.bak`/`.orig`.
5. A new document gets a number, a line in `docs/00_README.md`, and replaces (not duplicates) any older text on the same topic.
6. A new script gets a docstring saying what it does and when to run it; a one-off script is deleted after use.
7. Delete with `git rm` (history keeps it) and fix every link that pointed at it.
8. Never delete or rewrite: migrations, `.env*`, `data/`, test fixtures, the decision log, or another tool's uncommitted work.
9. Dev-database leftovers (test accounts, walk strategies) are removed by the task that created them, through the API, not SQL.

## 3. Routines

| When | What | Command / owner |
|---|---|---|
| Every task | All checks pass | `make check` (the tool doing the task) |
| Every task | Nothing stray | `git status` clean |
| Schema change | Migration up, down, no drift | `make migrate-check` |
| Weekly | Clutter report and clean-up | `make hygiene`, then the `repo-hygiene` skill (docs-keeper) |
| Weekly | Dependency updates | Dependabot PRs on GitHub; merge minor/patch after `make check`; majors as their own task |
| Weekly | Security advisories | `cd frontend && npm audit --omit=dev`; record what is left |
| Weekly | Database backup works | In `backend`: `python -m scripts.db_backup backup`, then `python -m scripts.db_backup restore backups/<file> --into algo_restore_check`, and drop that database |
| Phase end | Fresh clone, full checks, walks | `phase-closeout` skill |
| Phase end | Docs true to the code | `CONTINUE_HERE.md`, `README.md`, `docs/00_README.md`, board, decision log |
| Monthly | Review cost/margin rates and expiry/holiday calendars | Owner + data-dev |
| Monthly | Rotate broker API keys if the broker recommends it; confirm `.env` and `CREDENTIALS_KEY` are backed up off the machine | Owner |

## 4. Local clean-up

`make clean` removes caches, `__pycache__`, `.DS_Store` and `frontend/dist`. It never touches `data/`, `.env`, `backend/.venv` or `frontend/node_modules`.

## 5. Git and GitHub

- Push to a **private** GitHub repository after every working session (backup; CI runs there). Until then the code exists on one machine only.
- `main` is always runnable: `make check` passes before a push.
- Tag finished phases: `git tag phase-<id>`.
- When more than one person or tool works for long stretches, use a branch per task and merge through a pull request.

## 6. Clean-up log

| Date | What | Why |
|---|---|---|
| 2026-11-27 | Removed `COPILOT_SETUP.md` (content folded into `docs/14`); rewrote `README.md`, `docs/14`; `.sahaa` skill reduced to a pointer; `CONTINUE_HERE.md` cut from 135 to ~45 lines with history moved to `docs/HISTORY.md`; added `.editorconfig`, `.gitattributes`, `Makefile`, Dependabot config | README and tool files were out of date and duplicated the rules; no single-command check existed |
| 2026-11-28 | Stopped tracking `frontend/tsconfig.tsbuildinfo` and ignored `*.tsbuildinfo` | A build output that changed on every build and left the tree dirty |
| 2026-12-12 | Removed unused code. Frontend: `getMt5OrderRecord`, `listSweeps`, `getSweep`, `ACCOUNT_POLL_MS`, `MAX_REQUEST_BARS`, `menuLabel`, `menuItems`, `sweepRequestParameters`, `legendAt`, `Legend`, `changePercent` (and the tests that only covered them). Backend: `lots_from_qty`, `placeholder_margin`, `scale_ohlc`, `label_price`, `limit_distance`, `LiveBuilder`, `IN_FNO_V1_FUT/OPT`, `DEFAULT_COST_MODEL`. Kept: `RiskRejected`/`StaleData` (codes in `docs/05`), `DSL_SCHEMA_VERSION`, status tuples in `db/models.py` (document allowed values), registry plugins and test fakes under `app/`, all `backend/scripts` (documented tools), `mockups/` (listed in README) | Owner asked for a clean repo; nothing imported or called them |
| 2026-11-27 | Checked: no junk tracked in git; no unused backend module; `.gitignore` covers caches, env, data | Baseline |
