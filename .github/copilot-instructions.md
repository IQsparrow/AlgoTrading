# GitHub Copilot — Instructions

The development agent for this repo is defined in **`AGENTS.md`** (repo root). Follow it.

Key rules Copilot must respect in every suggestion:
- `docs/` is the source of truth; follow `docs/02_ROADMAP.md` order (M1→M6, then Phase 1b→5).
- All money uses Python `Decimal` / SQL `NUMERIC` — never `float`.
- Timestamps stored in UTC; keep IST session context.
- Strategies are versioned, immutable JSON DSL; never execute raw user code in the trading process.
- The deterministic risk engine is authoritative; AI/ML output can never bypass it.
- Paper and live trading are strictly separated.
- Data providers are swappable adapters (free now → paid later).
- Tech: FastAPI + Pydantic v2 + SQLAlchemy 2/Alembic + PostgreSQL + Redis (backend);
  React + TypeScript + Vite + the project's own token stylesheet and `components/ui` + React Flow + Lightweight Charts + Vitest (frontend);
  MQL5 for the MT5 bridge; Docker Compose, and native on the Windows VPS; Pytest, ruff, mypy; GitHub Actions.

See `AGENTS.md` and `docs/` for full detail.

## How we work (read `docs/21_DEV_OPERATING_MODEL.md`)
- Product intent: `docs/00_VISION.md`. Current tasks and status: `docs/BOARD.md`.
- Work one task at a time from a task spec. Pick the matching agent in `.github/agents/` and the skill in `.github/skills/`.
- End every task with the `verify-and-report` skill. Claims must match command output.
- Hard safety rules: never read or print `.env` or any key, token or login code; never set `LIVE_RUNNER_ENABLED=true`; the Indian broker is data only (no order call exists, do not add one); MT5 orders only on a DEMO account, only through the one order path, with every switch off by default; the owner does every login; never edit an old migration; never mix SYNTHETIC and REAL data. Full list: `docs/21` §7.

## Automatic agent routing (do this on every prompt, without being asked)
The owner may give a plain prompt with no agent named. Before doing anything:
1. If the prompt has an `Agent:` line, use that agent.
2. Otherwise choose by what the work touches:
   | The prompt is about | Act as (read this file first) |
   |---|---|
   | A new idea or requirement with no task spec, "plan", "break down" | `.github/agents/planner.agent.md` |
   | API routes, engines, backtest, paper, risk, database, migrations | `.github/agents/backend-dev.agent.md` |
   | Screens, forms, charts, anything in `frontend/` | `.github/agents/frontend-dev.agent.md` |
   | Market data, importers, F&O contracts, option pricing, live feed | `.github/agents/data-dev.agent.md` |
   | MT5 bridge, broker symbols, demo orders, bots, signal deployments, Trendline Breaker | `.github/agents/mt5-dev.agent.md` |
   | "check", "verify", "review", "test this", a report to validate | `.github/agents/qa-reviewer.agent.md` |
   | Board, decision log, status, phase close-out | `.github/agents/docs-keeper.agent.md` |
3. A feature that needs both server and UI: act as `backend-dev` first, finish and report the API contract, then act as `frontend-dev`. Then run the `qa-reviewer` checks.
4. Pick the matching skills in `.github/skills/` the same way (new feature → `new-feature`, bug → `bugfix`, a numbered fix list → `review-fixes`, and so on). Several can apply at once: on the VPS always `vps-windows` and `secrets-and-sessions`; anything that can reach an MT5 order `mt5-order-path`; any screen `ui-layout`.
5. Start your reply with one line: `Agent: <name> · Skill: <name>`. If the choice is unclear, ask one question instead of guessing.
