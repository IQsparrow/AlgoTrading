# Ragent

A personal algorithmic trading platform for the Indian market: charts, rule-based strategies, backtesting, and paper trading for equities, futures and options. **Paper trading only: the app places no real orders.**

## What it does today
- TradingView-style charts with indicators and bar replay.
- Strategy Studio: rule-based strategies stored as a versioned JSON DSL (no user code runs).
- Backtests with Indian cost models; repeatable results.
- Paper accounts with ledger, positions, risk limits, kill switch and reconciliation.
- F&O: continuous futures with rollover, option chain, ATM selection, Greeks and IV.
- Live paper trading on broker market data (Flattrade first), with alerts and a daily summary.
- Broker framework: brokers plug in behind one contract; keys are saved encrypted per user.

Data is SYNTHETIC unless a series is marked REAL. See `CONTINUE_HERE.md` for the current status.

## Run
```bash
cp .env.example .env
docker compose -f infra/docker-compose.yml up --build
```
- App: http://127.0.0.1:5173 · API health: http://127.0.0.1:8000/health
- First user: `docker compose -f infra/docker-compose.yml exec backend python -m scripts.create_owner`

## Use it
Step-by-step guide (screens, strategies, F&O backtests, paper trading, Forex): [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md).

## Check
```bash
make check
```

## Repository layout
| Path | Contents |
|---|---|
| `backend/` | FastAPI app (`app/`), Alembic migrations, scripts, tests |
| `frontend/` | React + TypeScript + Vite app |
| `infra/` | Docker Compose files (dev and production override) |
| `docs/` | Vision, plans, specs, decisions, board (start at `docs/00_README.md`) |
| `.github/` | CI, Copilot instructions, role agents, skills |
| `mockups/` | Early HTML design mockups (reference only) |
| `data/` | Local market-data files (not in git) |

## Working on it
- How we work, roles and Definition of Done: `docs/21_DEV_OPERATING_MODEL.md`
- Keeping the repo clean: `docs/23_MAINTENANCE.md`
- Rules for every AI tool: `AGENTS.md`

## Core rules
Decimal money only · UTC storage with IST sessions · versioned immutable strategy DSL · the risk engine is authoritative · paper and live never mixed · data providers are swappable adapters.
