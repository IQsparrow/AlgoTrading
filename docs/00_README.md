# Dual-Market AI Algorithmic Trading Platform — Documentation Index

> **Status:** M1–M6 and Phase 1b (F&O, live paper) are built. Current status: `CONTINUE_HERE.md`; tasks: `BOARD.md`.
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
| 13 | `13_GITHUB_AND_PORTABILITY.md` | GitHub and moving between machines |
| 14 | `14_USING_ANY_AI_TOOL.md` | Which file each AI tool reads |
| 15 | `15_GAPS_AND_ADDITIONS.md` | Plan gap review |
| 16 | `16_CHART_INTERACTION_AND_REPLAY.md` | Chart interaction and bar replay |
| 17 | `17_PHASE2_FOREX_FINAL.md` | Phase 2 Forex (simulation) plan |
| 18 | `18_ANALYTICS_DEFINITIONS.md` | Exact metric formulas |
| 19 | `19_PHASE1B_FNO_PLAN.md` | Phase 1b F&O plan |
| 20 | `20_LIVE_PAPER_PLAN.md` | Live paper trading (Flattrade) plan and checklist |
| 21 | `21_DEV_OPERATING_MODEL.md` | **How we work:** roles, agents, skills, Definition of Done |
| 22 | `22_WEEKEND_TRACKS.md` | Weekend two-track build (28–29 Nov 2026) |
| 23 | `23_MAINTENANCE.md` | Keeping the repo clean: routines and rules |
| 24 | `24_ADDING_A_BROKER.md` | Generic broker framework: contract, steps, Copilot prompt |
| 25 | `25_UI_DESIGN.md` | **Final UI design:** navigation, shell, tokens, components, every screen |
| 26 | `26_STRATEGY_IMPORT.md` | Strategy import plug point: importer contract, limits, API; bot analysers `trade_history` and `bot_text` |
| 27 | `27_TELEGRAM_SIGNALS.md` | Telegram signal reader: reader choice, untrusted text, links and rules, failure behaviour, owner steps |
| 28 | `28_MULTILEG_AND_PARTIAL_EXITS.md` | Partial exits and multi-leg option strategies (rule document 1.5, backtest only): rules, worked examples, refusals |
| 29 | `29_MT5_BRIDGE.md` | Forex through a broker: the MT5 bridge, steps, safety rules, owner setup |
| 30 | `30_UI_REVIEW_AND_PLAN.md` | UI review after MT5, bots and F&O were added: what drifted, the target structure, tasks UX-0 to UX-5 |
| – | `orderflow/` | **OrderFlow for gold:** repository analysis, architecture, plan, API, database, tests, task tracker. Start with `orderflow/TASK_TRACKER.md` |
| – | `indian-orderflow/` | **OrderFlow for Indian futures and options (Upstox):** audit, architecture, Upstox check, limits, tasks. Start with `indian-orderflow/README.md` |
| – | `USER_GUIDE.md` | **How to use the app:** screens, strategies, F&O backtests, paper trading, Forex |
| – | `00_VISION.md` | **Owner's vision and requirements** (outranks other docs) |
| – | `BOARD.md` | Current tasks and status |
| – | `HISTORY.md` | Round-by-round build history |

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
