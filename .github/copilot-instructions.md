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
  React + TypeScript + Vite + Tailwind + shadcn + React Flow + Lightweight Charts (frontend);
  Docker Compose on VPS; Pytest + Playwright; GitHub Actions.

See `AGENTS.md` and `docs/` for full detail.
