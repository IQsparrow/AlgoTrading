## 21. Testing audit

Run at 00:50–00:57 IST on 26 December, while other sessions were editing:

| Check | Result |
|---|---|
| Backend tests | **2,212 passed, 7 skipped** |
| Frontend tests | **1,388 passed** (150 files) |
| Types (mypy, tsc) and ESLint | Clean |
| Ruff | 1 long line in the Indian code; **passed on a later recheck** |
| Build | OK, with a large-bundle warning |

| Area | Covered | Missing | Priority |
|---|---|---|---|
| Orders, risk, bots | Strong | Resting-order cancel, unknown replies | P0 |
| Paper | Good | Concurrent steps, option marks, expiry | P1 |
| Providers | Broker conformance kit | One contract test for all data providers | P2 |
| Backtests | Good | Same bars through every engine | P2 |
| Database | SQLite | Postgres in CI, `alembic check` | P1 |
| UI workflows | Component tests | A few browser end-to-end tests | P2 |
| Real feeds | None possible offline | Recorded market sessions | P1 |
