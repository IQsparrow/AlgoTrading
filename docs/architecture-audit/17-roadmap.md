## 23. Roadmap and backlog

| Stage | Content |
|---|---|
| 0 Baseline | Commit current work; fill the vision; this audit saved to docs |
| 1 Critical fixes | S-02 to S-09 |
| 2 Cleanup | Shared halt, day and level helpers; support table; paper fixes |
| 3 Modularity | Bar source, market profile, history adapter, provider references |
| 4 UI | New navigation, watchlist, deployments, chart frame |
| 5 Strategy and execution | Parity tests, stop slippage setting, walk-forward |
| 6 Advanced | More order flow and options analytics, then brokers, ML |

| Task | Title | Pri | Size | Depends on | Acceptance |
|---|---|---|---|---|---|
| T-00 | Commit the three streams separately | P0 | S | Sessions finished | Clean tree, CI green |
| T-01 | Stop and kill really stop | P0 | M | T-00 | §24 |
| T-02 | Backup, prod volume, ignore backups | P0 | S | T-00 | A restore works on a copy |
| T-03 | MT5 account display | P0 | S | T-00 | Unknown never says DEMO; one account everywhere |
| T-04 | Unknown broker replies | P1 | S | Terminal walk | Timeout ends as `unknown`, then settles |
| T-05 | Bar source and no synthetic on real names | P1 | M | T-00 | A real instrument never gains generated bars |
| T-06 | Paper bookkeeping | P1 | M | T-01 | Parallel steps keep the ledger right |
| T-07 | Feed watchdog, MT5 alerts | P1 | M | T-00 | A silent socket reconnects |
| T-08 | Postgres in CI, lock dependencies | P1 | S | T-00 | `alembic check` runs on every push |
| T-09 | Engine support table | P2 | M | T-01 | Same refusals, one function |
| T-10 | Navigation and watchlist | P2 | L | Your approval of §16 | Old addresses still work |
