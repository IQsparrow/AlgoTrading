# 21 — Development Operating Model (how we build)

This file says **who does what, in which order, and when a task or phase is done**.
Every AI tool reads it after `AGENTS.md`. Product intent lives in `docs/00_VISION.md`; current status lives in `docs/BOARD.md`.

## 1. Tools and their jobs

| Tool | Job | Why |
|---|---|---|
| **Claude** (planner / reviewer) | Turns your requirement into a task spec, decides design, reviews reports, finds gaps, writes the next task | Strong at planning and review; used sparingly |
| **GitHub Copilot** (developer) | Implements one task at a time using the agents and skills in `.github/` | Daily coding; cheaper on tokens |
| **You** (owner) | Write requirements, approve specs, approve phase completion, do anything with real money, real logins or secrets | Final authority |

Rule: **one tool writes code at a time.** Claude does not edit code while Copilot is mid-task, and vice versa.

## 2. Agents (Copilot custom agents in `.github/agents/`)

| Agent | Owns | Never does |
|---|---|---|
| `planner` | Breaks a requirement into tasks in `docs/BOARD.md` with acceptance criteria | Writes code |
| `backend-dev` | `backend/app/**`, migrations, backend tests | Touches `frontend/`; enables live trading |
| `frontend-dev` | `frontend/src/**`, vitest tests | Changes API contracts without a backend task |
| `data-dev` | Data adapters, importers, F&O/market data, `backend/app/data`, `fno`, `live` feed | Mixes SYNTHETIC and REAL data; calls a broker without the owner |
| `qa-reviewer` | Runs checks, browser walks, reviews diffs against the spec and invariants, verifies report claims | Fixes code silently (reports, then hands back) |
| `docs-keeper` | `docs/BOARD.md`, decision log, `CONTINUE_HERE.md`, phase close-out | Changes code |

Copilot: pick the agent in the chat agent picker. Claude: read the agent file and act as that role.

## 3. Skills (step-by-step recipes in `.github/skills/`)

| Skill | Use when |
|---|---|
| `new-feature` | Any new feature: spec → backend → frontend → tests → walk → docs |
| `api-endpoint` | Adding or changing a FastAPI route |
| `db-migration` | Any model or schema change |
| `ui-component` | Adding a React screen, panel or form |
| `strategy-extension` | New indicator, DSL node or action |
| `data-adapter` | New data source, importer or broker market-data adapter |
| `bugfix` | Any bug: reproduce → failing test → fix → regression |
| `verify-and-report` | End of every task: checks + the fixed report format |
| `phase-closeout` | Closing a phase: acceptance check, fresh clone, docs, tag |
| `repo-hygiene` | Weekly or on request: find and remove clutter per `docs/23_MAINTENANCE.md` |

## 4. Lifecycle of a feature

```
Requirement (you, plain words)
  → Spec (Claude or planner): goal, scope, out of scope, acceptance criteria, files/areas, risks   → you approve
  → Tasks in docs/BOARD.md (≤ 1 day each, one owner agent each)
  → Build (Copilot agent + skill), one task at a time, one commit per task
  → Verify (qa-reviewer): tests, lint, walk, invariants → report in the fixed format
  → Review (Claude): reads report + diff summary, accepts or sends fixes
  → Done: BOARD updated; decision log if a decision changed
  → Phase gate (you): all phase tasks done + phase-closeout → tag
```

### Task spec template (Claude/planner writes it; paste into Copilot)

```text
TASK <ID>: <title>
Agent: <backend-dev | frontend-dev | data-dev | qa-reviewer | docs-keeper>
Skill: <skill name>
Goal: <one sentence, user-visible outcome>
In scope: <bullets>
Out of scope: <bullets>
Acceptance: <checkable bullets>
Docs to read: <files>
Risks/invariants: <look-ahead, Decimal, risk authority, paper/live separation, ...>
Stop after this task and report.
```

## 5. Definition of Done (every task)

- Acceptance criteria met and shown (test name, command output or walk observation).
- Tests added for new logic; all tests green: backend `pytest -q`, `ruff check .`, frontend `npm run lint`, `npm run test`, `npm run build`.
- Invariants intact: no look-ahead, Decimal money, risk engine authoritative, paper/live separated, one data source per series, reproducible backtest hash.
- Migration up and down works if the schema changed.
- Docs updated if behaviour or a decision changed.
- `git status` clean: every new file committed or ignored on purpose; no dead code or temporary files (`docs/23_MAINTENANCE.md`).
- One conventional commit (`feat|fix|test|docs|chore(scope): ...`).
- Report in the fixed format (`verify-and-report` skill). **Claims must match command output; never write "clean" or "passed" without the output tail.**

## 6. Phase gate

A phase is done only when: every task on `docs/BOARD.md` for that phase is Done, `phase-closeout` passed (fresh clone, full checks, browser walks listed in the phase), caveats are written down, and **you** approve. Then `git tag phase-<id>`.

## 7. Safety rules for every agent (hard)

- Never read, print, copy or summarize `.env`. Use `.env.example` for names only.
- Never set `LIVE_RUNNER_ENABLED=true`, never call Flattrade/Dhan or any broker, never place an order. Real logins and market-hours runs are done by the owner.
- Never add an order-placement method to a broker adapter (D75).
- Never edit an old migration; add a new one.
- Never mix SYNTHETIC and REAL data in one series.
- Never weaken a risk check or test to make something pass; report it instead.

## 8. Saving tokens (Copilot)

- One task per chat. Start a new chat per task.
- Pick the right agent; path-specific instructions in `.github/instructions/` load only for matching files.
- Point to docs by path instead of pasting them.
- Reports use the fixed short format; no long narration.
- Use Claude only for: new specs, design decisions, reviewing a finished task, phase gates.

## 9. Changing requirements

New idea or change of mind → write it in plain words in `docs/00_VISION.md` §6 (Change requests) → Claude turns it into a spec → you approve → tasks on the board. Nothing is built from a chat message alone.
