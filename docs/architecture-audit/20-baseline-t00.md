# T-00 baseline, 26 December 2026

Recorded on the code as it stood after the gold and Indian OrderFlow sessions had finished their work.

## Repository before T-00

| Item | State |
|---|---|
| Branch and commit | `main` at `5e6cbc6`, level with `origin/main` |
| Uncommitted | 338 files: 337 to keep and `.claude/launch.json` (never committed) |
| Staged, stashes, extra worktrees | none |
| Safety snapshot | `refs/backup/t00` (`17cab24`), all 337 files, on this Mac only |

To read one file back from the snapshot: `git show refs/backup/t00:<path>`.

## Workstreams

| Workstream | Content |
|---|---|
| Chart and backtest | Drawing tool rail (C-6), tick retention, backtest data source and fixes, sample-data copy (D135 to D138) |
| Gold OrderFlow | Phases 0 to 13 (VPS part open), strategy rules 1.7, migrations 0028 and 0029 (D139 to D149, D151) |
| Indian OrderFlow | Upstox, feed health, price ladder, watch list, heatmap, migration 0030 (D150) |
| Documents | OrderFlow plans and trackers, board, decisions, user guide, this audit |

Files that held lines of more than one workstream: `main.py`, `core/config.py`, `db/models.py`, `backtest/service.py`,
`fx/backtest_service.py`, `conftest.py`, `.env.example`, `AppShell.tsx` and its test, `lib/nav.ts` and its test,
`styles.css`, `api/client.ts`, `volumeProfilePrimitive.ts` and the shared documents.

## How the work was committed

While T-00 was testing, the Indian OrderFlow session committed and pushed the work to `main`:

| Commit | Content |
|---|---|
| `c702289` | Gold OrderFlow, Indian OrderFlow with the heatmap, drawing tools, tick clean-up, sample copy |
| `45b6bdd` | Documents, task board, user guide |
| `48692fa` | This audit folder (pushed on the owner's instruction) |

So the planned `baseline/t00` branch was not created. `c702289` and `45b6bdd` hold the snapshot exactly, without the audit
folder, so the code tested below is the code on `main`. The GitHub repository is public, so this audit, including the
weaknesses it lists, can be read by anyone.

## Test baseline

**On the owner's Mac** (Python 3.14.6, Node 22.19.0):

| Check | Result |
|---|---|
| Ruff, mypy, ESLint | Clean |
| Backend tests | 2,262 passed, 7 skipped, none failed |
| Frontend tests | 1,404 passed in 153 files |
| Type check and build | Passed; warning about a JavaScript chunk over 500 kB |

**On GitHub** (CI with Python 3.11 and Node 20): the run for `45b6bdd`, which holds all the code, passed (backend,
frontend and secret scan). The run for `48692fa`, documents only, was still in progress when this was written.

Not run: Postgres migration upgrade and downgrade (T-00 applies no migration), a Docker image build, and any broker or
live-feed check.

## Migration state (read only)

| Where | Revision |
|---|---|
| Code | 30 migrations, one head: `0030_india_orderflow_watch` |
| Development database | `0030_india_orderflow_watch` |
| Sample-data copy | `0027_market_ticks` |

Migrations 0028 to 0030 were already applied to the development database before they were committed. Never edit or
renumber them; add a new migration instead.

## Where the code differs from the audit

| Audit said | Now |
|---|---|
| Production loses the gold recordings on redeploy (S-05); no restart policy | **Fixed** by gold phase 13 (`infra/docker-compose.prod.yml`) |
| 29 migrations, 59 tables | 30 migrations, 60 tables |
| Gold phase 13 next; Indian phase 1 | Phase 13 done except the VPS walk; Indian price ladder, watch list and heatmap built |
| Phase 12 shown as TODO in the tracker table | Tracker now says tested |
| Board item HK-01 records a private GitHub remote (not in the audit) | GitHub reports the repository as **public** |
| `backup.sh` fails on the app's database address | Still true. A separate `scripts/orderflow_backup.py` handles the address (read, not run) |

Checked again in the code and still true: resting MT5 orders survive Stop and the kill switch; the India global kill
does not cover a manual paper step; synthetic series are extended on read; MT5 timeout replies are not handled
separately; India paper has no row lock; the Flattrade socket has no timeout; an unknown MT5 account shows as DEMO in
the header; `backups/` is not git-ignored.

Still stale elsewhere: parts of `CONTINUE_HERE.md` and `docs/29` describe built features as not built.

## Branches and worktrees from here

1. `main` at `48692fa` is the baseline. It is on GitHub.
2. Each new task gets its own branch and worktree, started from `main`.
3. Only one session writes in the main folder at a time, because the running app reads it.
4. A worktree must not start a second backend against the development database with different migrations.
5. `refs/backup/t00` is no longer needed, because the work is on GitHub. Deleting it is optional.

## Safe next tasks

T-01 to T-10 are on the board (`docs/BOARD.md`). Start with T-01 (Stop means stop), then T-02 (backup) and T-03 (MT5 account display).
T-01 and T-03 both touch the header, so run them one after the other.
