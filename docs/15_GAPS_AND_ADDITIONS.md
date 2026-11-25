# 15 — Plan Gap Review & Additions

A senior-architect pass over the plan. The core (data → indicators → strategy → backtest → paper → risk) is solid. These are the **real gaps worth addressing** — split into "add to MVP now (cheap, high value)", "add soon", and "deliberately deferred".

## A. Add to MVP now (small effort, prevents pain later)

1. **Config & environment management**
   - `.env.example` + a typed settings loader (Pydantic `BaseSettings`). One place for DB URL, Redis URL, secrets. Prevents scattered config.
2. **Database seeding / fixtures**
   - A seed script: 1 user, 1 paper account, a few instruments, sample OHLCV CSV. Lets you demo/test from a fresh clone instantly.
3. **Error taxonomy + consistent API errors**
   - Single error model (`{code, message, details}` — already in API spec) with an exception→HTTP mapper. Define codes early (e.g. `RISK_REJECTED`, `STALE_DATA`, `VALIDATION_ERROR`).
4. **Logging & correlation IDs**
   - Structured JSON logging from day 1 + a request/trace id threaded through order→fill→risk events. Huge for debugging trading flows. (Full Prometheus/Grafana stays Phase 5.)
5. **Timezone/session helper as a first-class module**
   - NSE/BSE session hours, holiday calendar loader, UTC↔IST conversions, "is market open?" — used by data, backtest, paper, risk. Build once in `core`.
6. **Data-quality gate**
   - Explicit quality flags on candles (gap/dupe/outlier) + a rule that backtests refuse low-quality ranges (referenced in backtest spec — make it a concrete module).
7. **Migration & backup basics**
   - Alembic from the first model; a documented `pg_dump` backup/restore command (even a cron on the VPS). Cheap insurance for a trading DB.

## B. Add soon (right after MVP foundation, before heavy features)

8. **Rate-limiting & provider abstraction details**
   - Even for free data: a throttle + retry/backoff wrapper in the data adapter interface, so swapping to a paid broker API later is trivial and safe.
9. **Observability-lite**
   - A `/health` and `/ready` endpoint + a simple metrics counter (orders, rejects, fills) exposed as JSON. Prometheus proper = Phase 5.
10. **Analytics definitions doc**
    - Lock exact formulas for every metric (drawdown, profit factor, expectancy, Sharpe-like) so backtest and live analytics never disagree. (Partly in doc 07 — make it a precise reference.)
11. **Notification channel**
    - Start with in-app notifications table (already in ERD) + optional email/Telegram webhook for kill-switch / daily-loss events. Useful even in paper mode.
12. **Trade journal + tagging UX**
    - Already in ERD; make sure the MVP UI exposes it (notes/tags per trade) — it's a core learning tool for you.

## C. Deliberately deferred (don't build yet — noted so they're not forgotten)

- Multi-user / RBAC (single-user for now).
- Full parallel multi-account orchestration/backpressure (Phase 7).
- Options Greeks / IV engine (Phase 1b).
- Forex engine (Phase 2).
- All AI/ML/CV/LLM (Phase 3).
- Live broker + SEBI compliance machinery (Phase 4).
- Prometheus/Grafana/Sentry/MLflow (Phase 5).

## D. Risk/accuracy items to not forget (already implied — making explicit)

- **Corporate-action adjustment** for equities (splits/bonuses) — raw provider data (e.g. Zerodha) is unadjusted and will corrupt backtests. Add an adjustment step in the data module when real data is used.
- **Expired-contract capture** (F&O, Phase 1b): start self-capturing the daily instrument master going forward so past expiries are backtestable later.
- **Clock/latency discipline**: stale-data guard thresholds defined per timeframe.

## E. Suggested new docs/modules to create during M1–M2
- `docs/16_ANALYTICS_DEFINITIONS.md` (exact metric formulas) — create at M5.
- `core/sessions.py`, `core/money.py`, `core/time.py`, `core/errors.py`, `core/logging.py` — create at M1.
- `scripts/seed.py`, `scripts/backup.sh` — create at M1/M2.

---

### Recommendation
Fold **Section A (1–7)** into Milestone 1–2 scope (they're small and prevent rework). Keep Section B for the window right after the foundation. Everything in C stays on the roadmap as-is. I've added the key open items to the decision log.
