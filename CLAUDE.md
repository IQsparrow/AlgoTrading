# Claude Code — Project Agent

The master development agent for this project is defined in **`AGENTS.md`** (repo root).
Read it before any task, then read the relevant file(s) in `docs/` (source of truth; start at `docs/00_README.md`).

Non-negotiables: Decimal money only · UTC storage + IST context · versioned immutable strategy DSL (no raw user code) · risk engine authoritative (AI never bypasses) · paper/live strictly separated · swappable data adapters · follow roadmap order (M1→M6, then Phase 1b→5) · keep repo `docker compose up`-runnable on a fresh machine.

Reuse existing patterns; create reusable modules/helpers when a pattern repeats. Test per `docs/10_TESTING_STRATEGY.md`.
