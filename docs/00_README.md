# Dual-Market AI Algorithmic Trading Platform — Documentation Index

> **Status:** Planning complete (Milestone 0). Implementation starts at Milestone 1.
> **Scope (Phase 1):** Indian market only, paper trading only (no live money, no AI).
> **Deployment:** Docker Compose on a VPS (not AWS).

This `docs/` folder is the single source of truth for the platform's design.
Read documents in order.

## Document Map

| # | Document | Purpose |
|---|----------|---------|
| 00 | `00_README.md` | This index |
| 01 | `01_PRD.md` | Product Requirements Document (improved) |
| 02 | `02_ROADMAP.md` | MVP scope + phased release roadmap |
| 03 | `03_ARCHITECTURE.md` | System architecture, module boundaries, data flow |
| 04 | `04_DATABASE_ERD.md` | Database entities & relationships |
| 05 | `05_API_SPEC.md` | REST + WebSocket API design |
| 06 | `06_STRATEGY_DSL_SPEC.md` | Visual strategy builder + safe DSL spec |
| 07 | `07_BACKTEST_PAPER_SPEC.md` | Backtesting + paper-trading engine spec |
| 08 | `08_RISK_SECURITY_SPEC.md` | Risk engine + security spec |
| 09 | `09_AI_ML_PLAN.md` | AI/ML research & model-lifecycle plan (later phases) |
| 10 | `10_TESTING_STRATEGY.md` | Testing & acceptance strategy |
| 11 | `11_DECISION_LOG.md` | Architecture & product decision log |
| 12 | `12_LEARNING_ROADMAP.md` | Learning roadmap linked to implementation |

## Guiding Principle (from concept)

> **Build the trading foundation first. Add intelligence only after the data, strategy, backtesting, execution, and risk foundations are reliable.**

## Non-Negotiable Rules

1. Rule-based trading must work fully **without** AI.
2. AI can **never** bypass the deterministic risk engine.
3. All money uses `Decimal` / `NUMERIC` — never `float`.
4. Timestamps stored in **UTC**; IST session context retained.
5. Strategy DSL is **versioned & immutable**; no raw user code executed in the trading process.
6. Paper vs live activity must never be confused in the UI.
7. Data providers are **swappable adapters** (free now → paid later).

## Confirmed Decisions (Phase 1)

- Data provider: **start free/sample (CSV + free sources)**, upgrade later.
- Instruments: **stocks + index + F&O** (equity/index implemented & validated first, F&O as Phase 1b — engine is F&O-capable from day one).
- Deployment: **Docker Compose on VPS**.
- Budget: **free tier now**, upgrade later.
- Historical depth: **~5 yrs daily + 1 yr intraday**.
- Phase 1 = **paper trading only, no live money**.
