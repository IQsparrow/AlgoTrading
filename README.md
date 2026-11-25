# Dual-Market AI Algorithmic Trading Platform

Personal, VPS-hosted algo trading platform. **Phase 1 = Indian market, paper trading only, no AI.** Forex, F&O, AI, and gated live execution come in later phases.

## Status
Planning complete (Milestone 0). Implementation starts at Milestone 1.

## Docs (source of truth)
See [`docs/`](./docs/00_README.md) — PRD, roadmap, architecture, ERD, API, strategy DSL, backtest/paper, risk/security, AI plan, testing, decision log, learning roadmap, GitHub/portability.

## Development agent
This project uses **one master development agent**: `algo-platform-dev`
(`.sahaa/skills/algo-platform-dev/SKILL.md`). Call it for any dev task — it reads
`docs/`, reuses skills, and creates new reusable skills when a repeatable pattern appears.

## Run (after Milestone 1 scaffolding)
```bash
cp .env.example .env      # fill secrets
docker compose -f infra/docker-compose.yml up --build
```

## Continue on another machine
```bash
git clone <repo> && cd <repo>
cp .env.example .env
docker compose -f infra/docker-compose.yml up --build
# open project → call the algo-platform-dev agent to continue
```

## Core rules
Decimal money only · UTC storage + IST context · versioned immutable strategy DSL (no raw user code) · risk engine is authoritative (AI never bypasses it) · paper and live never mixed · data providers are swappable adapters.
