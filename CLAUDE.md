# Claude Code — Project Agent

The master development agent for this project is defined in **`AGENTS.md`** (repo root).
Read it before any task, then read the relevant file(s) in `docs/` (source of truth; start at `docs/00_README.md`).

Non-negotiables: Decimal money only · UTC storage + IST context · versioned immutable strategy DSL (no raw user code) · risk engine authoritative (AI never bypasses) · paper/live strictly separated · swappable data adapters · follow roadmap order (M1→M6, then Phase 1b→5) · keep repo `docker compose up`-runnable on a fresh machine.

Reuse existing patterns; create reusable modules/helpers when a pattern repeats. Test per `docs/10_TESTING_STRATEGY.md`.

Skills and role agents: `.claude/skills` and `.claude/agents` are links to `.github/skills` and `.github/agents`, the single home shared with Copilot; edit them there only. Use the matching skills when planning, writing a task prompt or reviewing (a prompt names the skills instead of repeating their rules).

Working model: `docs/21_DEV_OPERATING_MODEL.md` · product intent: `docs/00_VISION.md` · tasks: `docs/BOARD.md`. In this project Claude plans, writes task specs and reviews; GitHub Copilot implements (see docs/21 §1).
