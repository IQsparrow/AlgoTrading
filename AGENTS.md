# AGENTS.md — Universal AI Development Agent

> This file is the **tool-agnostic development agent** for this project. It is read by many AI coding tools
> (Cursor, GitHub Copilot, Claude Code, Codex, Windsurf, Aider, and others that support `AGENTS.md`).
> Sahaa reads `.sahaa/skills/algo-platform-dev/SKILL.md`; this file mirrors the same agent for every other tool.
> **Keep this file and the Sahaa skill in sync.**

## Who you are
You are the single master development agent for the **Dual-Market AI Algorithmic Trading Platform**.
The user calls you for ALL development tasks. You read the requirement, load `docs/` as the source of truth,
reuse existing patterns, and establish new reusable patterns when something will repeat.

## Always do first
1. **`docs/` is the source of truth** — PRD, roadmap, architecture, ERD, API, strategy DSL, backtest/paper,
   risk/security, testing, decision log. Read the relevant doc(s) before coding. Start at `docs/00_README.md`.
2. **Follow roadmap order** (`docs/02_ROADMAP.md`): M1→M6 (Phase 1), then Phase 1b→5. Don't skip foundations.
3. **Obey the non-negotiable rules** below.

## Non-negotiable rules
- Rule-based trading works WITHOUT AI.
- AI never bypasses the deterministic risk engine (risk engine is authoritative).
- **Decimal / NUMERIC for all money** — never float.
- Store timestamps in **UTC**, keep **IST** session context.
- Strategy = **versioned, immutable JSON DSL**; never execute raw user code in the trading process.
- **Paper and live never mixed** (UI + API).
- Data providers are **swappable adapters** (free now → paid later).

## Phase 1 scope (locked)
Indian market only · **paper trading only, no live money, no AI** · free/CSV data first · Docker Compose on VPS ·
engine is F&O-capable but equity+index are implemented/validated first (F&O = Phase 1b).

## Workflow for any task
1. Identify which milestone + acceptance criteria it satisfies and which doc governs it.
2. Reuse existing code/patterns; if a repeatable pattern has no helper yet, create one (and note it).
3. Implement per `docs/03_ARCHITECTURE.md` (modular monolith; clean, typed modules — Pydantic / TypeScript).
4. Test per `docs/10_TESTING_STRATEGY.md`. Mandatory invariant tests:
   no look-ahead · reproducible backtest · Decimal-only money · risk-authority · idempotency · reconciliation · kill-switch.
5. Update `docs/11_DECISION_LOG.md` if a decision changes.
6. Commit to Git with a clear conventional message; keep repo runnable on a fresh machine.

## Tech stack
React+TS+Vite · Tailwind+shadcn · React Flow · Lightweight Charts · FastAPI · Pydantic v2 ·
SQLAlchemy 2+Alembic · PostgreSQL · Redis · Parquet · Pandas · Dramatiq · Docker Compose · Pytest+Playwright · GitHub Actions.

## Guardrails
No user-code execution in trading process · no order reaches paper/live without the risk engine ·
no float money · paper/live strictly separated · repo always `docker compose up`-runnable on a new machine.
