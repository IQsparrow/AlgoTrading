# Indian OrderFlow — repository audit

Checked on 2026-12-25 against the working tree on `main`. "Sparrow" in the request is this repository (shown as "Ragent"). No code was changed for this audit.

## 1. What the platform is today

| # | Asked | Found | Where |
|---|---|---|---|
| 1 | Frontend | React 18, TypeScript 5, Vite 6, vitest; own token stylesheet, shared parts | `frontend/src`, `components/ui` |
| 2 | Backend | Python 3.11, FastAPI, Pydantic 2 | `backend/app` |
| 3 | API | REST under `/api/v1`, one router per area, `AppError` classes for errors | `backend/app/api` |
| 4 | Sign-in | Bearer token and refresh cookie; roles `owner` and `member` | `api/deps.py` |
| 5 | Brokers | A plug-in contract; Flattrade is the only plug-in. Market data only, **no order method** (D75) | `app/brokers`, `docs/24_ADDING_A_BROKER.md` |
| 6 | Market data | Flattrade live quotes, 5-level depth (C-4), recorded prints (C-5); gold order flow from Binance | `app/live`, `app/market`, `app/orderflow` |
| 7 | WebSocket | Client: Flattrade and Binance. Server: one socket for the gold screens | `live/feed.py`, `orderflow/stream.py`, `api/orderflow_ws.py` |
| 8 | Database | PostgreSQL 16, SQLAlchemy 2, Alembic (at `0028`) | `db/models.py` |
| 9 | Cache | Redis: limits, sessions, broker session store | `infra/docker-compose.yml` |
| 10 | Charts | `lightweight-charts` 4.2; own canvas drawing for heatmap, footprint and ladder | `components/orderflow`, `components/chart` |
| 11 | Dashboard | Market switch (India, Forex), one row of menu items, tabs inside | `lib/nav.ts`, `components/shell` |
| 12 | Strategy builder | Form over a strict, versioned rule document (1.0 to 1.6; 1.7 is being built for gold) | `app/strategies`, `StrategyForm.tsx` |
| 13 | Backtests | Bar-based engines for equity, futures, options, Forex | `app/backtest`, `app/fno`, `app/fx` |
| 14 | Paper trading | Bar-based engine with Indian costs; the risk check has the last word | `app/paper` |
| 15 | Live trading | **None, on purpose.** Flattrade is paper only; MT5 is demo only | D75, D115 |
| 16 | AI | Provider contract; every number in an answer is checked against supplied facts | `app/ai` |
| 17 | Telegram | Bot alerts and a signal reader | `app/telegram`, `app/alerts` |
| 18 | Logging | JSON logs with redaction of secrets; no metrics server | `core/logging.py` |
| 19 | Docker | Compose on the Mac (backend, db, redis, frontend) | `infra/` |
| 20 | Windows server | The VPS runs **natively, without Docker**, beside the MT5 terminal | skill `vps-windows` |
| 21 | Settings | One `Settings` class read from `.env`; `.env.example` lists every name | `core/config.py` |
| 22 | Tests | 142 backend test files (about 1,950 tests), 141 frontend files (about 1,330 tests); CI runs ruff, mypy, pytest, eslint, vitest, build | `.github/workflows/ci.yml` |
| 23 | Conventions | Decimal money, UTC storage with IST on screen, no blue, plain words, one decision log | `AGENTS.md`, `docs/11` |
| 24 | Instruments | F&O underlyings and contracts from Flattrade's public files, refreshed daily; expiry and ATM helpers | `app/fno`, `app/options/selection.py` |
| 25 | Background jobs | asyncio tasks started in the app's `lifespan`; no separate scheduler | `app/main.py` |

## 2. What can be reused

| Need | Reuse |
|---|---|
| Token storage | `broker_connections`: secrets encrypted with Fernet, never returned by any route (D91). Upstox becomes a broker plug-in with auth kind `token`; the Connections screen builds its form by itself |
| Start, stop, "feed left on" | One row in `system_controls`, as the gold feed does |
| Integer prices and quantities | `orderflow/types.py` (`ticks`, `steps`, `InvalidData`) |
| Heatmap columns, ladder | `orderflow/heatmap.py`, `orderflow/dom.py`: they already know a "proven range" outside which nothing is drawn |
| Fault log | `orderflow/quality.py` |
| Recording | `orderflow/files.py`, `packing.py`, `recorder.py`: hourly Parquet files, packed minutes in PostgreSQL, crash recovery, clean-up (D144) |
| Replay | `orderflow/replay.py`: the live code fed from files (D145) |
| Gaps, swings, VWAP, profile maths | `orderflow/structure.py`, `orderflow/profile.py` (pure functions) |
| Live screens | `orderflow/stream.py` (socket rules), the canvas heatmap and ladder, `flowChart.ts` |
| Contract choice | `app/fno/expiry.py`, `options/selection.py` (`atm_strike`), `core/sessions.py` (trading days) |
| Alerts | `app/alerts` (Telegram, email, throttle) |
| AI | `app/ai` with its number check |
| Session rule for estimates | `live/tick_recorder.classify` (quote rule, then tick rule), already labelled as an estimate |

## 3. What is missing

- An Upstox plug-in: token check, feed address, binary (Protobuf) decoding, subscriptions.
- Upstox instrument keys: the app's contract list comes from Flattrade's files and has no Upstox key.
- A book that is a **picture of a few levels** per update (five on the free feed; a paid feed may send 30 or 200, or changes with sequence numbers: see `03-market-data-contract.md`). The gold book is built from a snapshot plus changes with sequence numbers; that code does not fit.
- More than one instrument at a time. The gold service runs one feed for one contract.
- Indian sessions for order flow: 09:15 to 15:30 IST, holidays, daily contract change.
- Volume from the day's running total instead of from trades.

## 4. Integration risks

1. **Another session is building gold phases 10 to 13 in this same folder.** Shared files (`main.py`, `config.py`, `.env.example`, `nav.ts`, `models.py`, migrations) must have one writer at a time. Indian code starts when gold is finished.
2. The gold engines are imported, not copied. A change for India must not change a gold result: gold's tests are the guard.
3. India > Markets > Depth and flow (Flattrade, C-4 and C-5) already shows depth and estimated flow. Two places for the same thing would confuse. See architecture section 9.
4. One backend process runs everything. More feeds mean more work on one event loop; it has to be measured (gold alone used 0.9% of a core).
5. A broker plug-in can be chosen as the "live" broker for paper trading. Upstox must not be offered there until it has a full live stack.

## 5. Recommended changes

| Change | When |
|---|---|
| New package `backend/app/india_orderflow/` and router `api/india_orderflow.py` | Phase 1 |
| Broker plug-in `brokers/upstox.py` (descriptor, `validate`, `check`), one import line in the registry | Phase 1 |
| Settings `INDIAN_ORDERFLOW_*` in `config.py` and `.env.example` | Phase 1 |
| India > OrderFlow gets its own tabs; the gold tabs stay under Forex only | Phase 2, with the first Indian screen |
| Recording tables, or reuse of the `of_*` tables | Phase 3, after the message rate is measured |

## 6. Dependency changes

None. The plan named `protobuf`; phase 1 replaced it with a small reader of our own (`providers/upstox_wire.py`), which reads only the fields we use. It is tested against bytes written by Google's library. This keeps the shared dependency file and the VPS install unchanged.

No new database, no Redis use, no Upstox SDK (it would add an HTTP stack the app already has).

## 7. Proposed file structure

```text
backend/app/brokers/upstox.py            plug-in: fields, token check
backend/app/india_orderflow/
  providers/base.py                      provider contract and capabilities
  providers/upstox.py                    address, socket, subscriptions, contract file
  providers/upstox_wire.py               reads the feed's binary messages
  providers/replay.py                    recorded files as a provider (phase 8)
  instruments.py                         Upstox contract file, current future, ATM strikes, rollover
  events.py                              normalised tick, depth level, quality labels
  book.py                                book of any depth (picture or changes) and its figures
  collector.py                           one connection, many instruments, health
  validation.py                          counts what the feed really sends (phase 7's questions)
  service.py                             start, stop, remembered state
  (heatmap, walls, profile, recorder, replay: thin layers over app/orderflow engines, by phase)
backend/app/api/india_orderflow.py       REST
backend/tests/test_india_orderflow_*.py
frontend/src/api/indiaOrderflow.ts
frontend/src/components/india-orderflow/
docs/indian-orderflow/
```

The request's folder list (heatmap, dom, liquidity, footprint, cvd and so on) is met by files, added when their phase is built. Empty folders are not created.

## 8. Migrations

Phase 1 needs none. Phase 3 takes the next free number; gold phase 12 may take one first, so the number is not fixed now.

## 9. Backward compatibility

- No existing route, table or screen changes in phases 0 and 1.
- Stored strategies, backtests and their result hashes are not touched.
- `INDIAN_ORDERFLOW_ENABLED=false` turns the module off. It is on by default since 2026-12-26 (D150), because nothing connects before the owner presses Start.
