# 11 — Decision Log

Format: Decision · Options · Recommendation · Reason · Status (proposed / approved / rejected).

| # | Decision | Options | Recommendation | Reason | Status |
|---|----------|---------|----------------|--------|--------|
| D1 | Phase 1 market | IN only / IN+Forex together | **IN only** | Forex adds session+spread complexity; ship IN first | **Approved** |
| D2 | Phase 1 execution | Paper only / include live | **Paper only** | Avoids SEBI live burden; proves foundation safely | **Approved** |
| D3 | Data provider (MVP) | Zerodha ₹500 / Angel free / CSV+free | **Start free/CSV**, paid later | Zero cost now; swappable adapter | **Approved** |
| D4 | F&O in MVP | Full in M5 / equity-first then Phase 1b | **Equity+index first, F&O Phase 1b (engine F&O-capable from day 1)** | F&O backtesting 5–10× harder; avoid delaying first testable idea | **Approved** |
| D5 | Deployment | AWS/GCP / VPS | **Docker Compose on VPS** | Cost + simplicity for personal use | **Approved** |
| D6 | Architecture | Microservices / modular monolith | **Modular monolith + workers** | Solo dev; avoid premature complexity | **Approved** |
| D7 | Background jobs | Celery / Dramatiq / asyncio | **Dramatiq (asyncio ok for MVP)** | Lighter than Celery | Proposed |
| D8 | Money type | float / Decimal | **Decimal / NUMERIC everywhere** | Correctness; avoid float errors | **Approved** |
| D9 | Strategy authoring | raw code / versioned DSL | **Versioned immutable JSON DSL** | Safety + reproducibility; no code exec | **Approved** |
| D10 | AI in MVP | yes / no | **No AI in Phase 1; LLM assistant first in Phase 3** | Foundation before intelligence | **Approved** |
| D11 | Monitoring stack | Prometheus/Grafana/Sentry now / later | **Defer to Phase 5** | Over-engineering for MVP | Proposed |
| D12 | Historical depth | — | **~5y daily + 1y intraday** | Sufficient for MVP backtests | **Approved** |
| D13 | Budget | — | **Free now, upgrade later** | User decision; keep providers swappable | **Approved** |
| D14 | Intraday/daily data while Yahoo is blocked (HTTP 429) | Wait / real CSV only / deterministic synthetic | **Deterministic synthetic series, labelled SYNTHETIC in API and UI**; replace with a real adapter later | Every timeframe needs bars now; labelling keeps it honest; swappable adapter | **Approved** |
| D15 | Live chart transport | WebSocket / polling | **Polling `GET /live/candles` every 3 s in latest mode** | Simple and sufficient for M2; WebSocket deferred to paper trading | **Approved** |
| D16 | Instrument universe | Hand-picked list / NSE master | **NSE `EQUITY_L.csv` plus index specs, upserted by `scripts/import_universe.py`** | Full universe without a paid feed | **Approved** |
| D17 | Sample data | Seed CSV bars / none | **No seeded CSV bars; synthetic series auto-provisioned on first read** | Removes a mixed real/fake series per instrument | **Approved** |
| D18 | Local port mapping | 5432/6379 / remapped | **Postgres 5433, Redis 6380 on host** | Avoids clash with an existing local stack | **Approved** |
| D19 | Email field type | `EmailStr` / `str` | **`str` for login identifier** | `EmailStr` rejects `owner@local` (no TLD) | **Approved** |

## Open Questions (revisit before relevant phase)
- Q1: Which free/CSV data source exactly for first ingest? (e.g., NSE bhavcopy, yfinance, sample CSV) — decide at M2.
- Q2: Which broker for Phase 4 live? (Zerodha richest orders vs Angel/Fyers free data) — decide before Phase 4.
- Q3: VPS provider/region + sizing — decide before first deploy.
- Q4: Forex data source for Phase 2 — research then.
- Q5: Notification channel beyond in-app? (email / Telegram webhook for kill-switch/daily-loss) — decide at M2–M6.
- Q6: Corporate-action adjustment source for equities (splits/bonuses) — needed when real data replaces sample CSV.

## Additions from Plan Gap Review (docs/15)
| # | Decision | Recommendation | Status |
|---|----------|----------------|--------|
| M1 | Milestone 1 Foundation | implemented: core(money/time/sessions/errors/logging), DB models+Alembic, auth, health/ready, Docker Compose (VPS), seed+backup, CI, 11 tests green | **Done** |
| D14 | Config management | Pydantic BaseSettings + .env.example (M1) | **Approved (done)** |

| D15 | DB seeding | seed script with sample user/account/instruments/CSV (M1) | **Done** |
| D16 | Error taxonomy | single error model + exception→HTTP mapper (M1) | Proposed |
| D17 | Logging | structured JSON logs + correlation/trace id (M1) | Proposed |
| D18 | Sessions module | NSE/BSE hours+holidays+UTC/IST helper in core (M1) | Proposed |
| D19 | Data-quality gate | quality flags + backtest refuses low-quality ranges (M2) | **Partly done (M2):** quality flags on ingest and candle rows. Backtest refusal gate pending M5. |
| D20 | Backups | Alembic from first model + documented pg_dump backup/restore (M1) | Proposed |
| D21 | Adapter throttle | retry/backoff + rate-limit wrapper in data adapter (post-MVP, before paid API) | Proposed |
| D22 | Analytics definitions | exact metric formulas doc (docs/16) at M5 | Proposed |
| D23 | Corporate actions | split/bonus adjustment step in data module when real data used | Proposed |
| D24 | Chart bar-replay | TradingView-style pan/zoom/replay; reuse candle API + engines; no look-ahead on visible compute (docs/16) | **Approved** |
| D25 | Replay practice orders | isolated `mode='replay-practice'`, never mixed with paper/live (docs/16) | Proposed |
| D26 | Phase 2 Forex | simulation/paper only `global-sim`; reuse engines + FX-specific spread/pip/lot/sessions; final plan (docs/17) | **Approved** |
| D27 | Indicators server-side | indicators computed in backend (`app/indicators`) via `GET /api/v1/indicators` with `to` cutoff = last visible bar; client only aligns by time (M3) | **Approved** |
| D28 | Replay is client-driven, no future fetch | start fetches first bar on/after chosen IST day + history up to it; step forward fetches only the next bar; step back drops the last bar; indicators requested with `to` = cursor (M3, D24 follow-up) | **Approved** |
| D29 | Oscillator pane as separate chart | RSI/MACD/ATR in a second lightweight-charts instance, time-synced one-way by logical range; both price scales share `minimumWidth` 72 so bars align (M3) | **Approved** |
| D30 | Multi-timeframe overlay | higher-timeframe overlays on a lower-timeframe chart are implemented (see D31); supersedes the earlier deferral | **Approved** |
| D31 | Higher-timeframe overlay uses completed bars | a higher-timeframe value is shown only once its bar has closed (`row time + htf length <= chart bar time`); lower-timeframe overlays are skipped; overlay title gets a ` · {tf}` suffix; series are served per timeframe, not aggregated from each other (M3) | **Approved** |
| D32 | Replay speed | 0.25x–10x; interval = 1000 / speed ms; 1x = one bar per second (M3) | **Approved** |
| D33 | Strategy DSL storage (M4) | DSL v1 stored as JSON; each version is an immutable snapshot with normalized form; nested groups use `type:"group"` | **Approved** |
| D34 | Strategy validation (M4) | Deterministic validator returns path-based errors; invalid versions are rejected with 422 and `details.errors` | **Approved** |
| D35 | Strategy engine (M4) | Long-only, bar-close signals; evaluated bar-by-bar on the full history with a `to` cutoff so indicators are warmed up | **Approved** |
| D36 | Strategy UI (M4) | React Flow v11 (`reactflow`) read-only graph; templates defined in code | **Approved** |
| D37 | Replay strategy markers (M4) | Markers come from the signals endpoint at the replay cursor; shown only when the strategy timeframe matches the chart | **Approved** |
| D38 | Backtest cost model (M5) | Indian equity intraday model `in_equity_intraday_v1`; costs itemized per leg (brokerage with cap, STT, exchange txn, SEBI, stamp duty, GST); rates are approximate and the UI shows a review caveat | **Approved, rates to review** |
| D39 | Backtest execution rules (M5) | Bar-close decisions fill at the next bar's open; stop and target checked intrabar from the bar after fill; stop wins when both touch on the same bar; MIS square-off at the close of the last bar of each IST day; cash-only sizing (no leverage); long-only | **Approved** |
| D40 | Backtest run semantics (M5) | Synchronous run (no background worker in Phase 1); 1d timeframe refused; quality gate refuses ranges with gaps; trailing stops refused; a refused run stores nothing | **Approved** |
| D41 | Backtest reproducibility (M5) | `result_sha256` over the canonical JSON of results; a rerun with identical inputs must yield an identical hash (verified in API tests and the UI "Re-run and compare") | **Approved** |
| D42 | Exposure definition (M5) | A bar counts as exposed when a position is held during it, including a position filled at that bar's open and squared off at its close; corrected after browser verification | **Approved** |
| D43 | Backtest UI date mapping (M5) | `From` and `To` are IST calendar dates, inclusive; sent as `from` = start of From day and `to` = 23:59:59 IST of To day; `account_id` deferred to M6 | **Approved** |
| D44 | Instrument picker limit (M5) | Search-based picker in backtest and paper (1b-a). The old 200-row dropdown is gone. Watchlist search was already unbounded by the cap | **Fixed in 1b-a** |
| D45 | Paper engine semantics (M6) | Same rules as the backtest simulator (shared fill, sizing, and exit helpers). A bar is processed only once the next bar exists; orders decided on bar i fill at the open of bar i+1. Parity with `simulate()` is enforced by tests | **Approved** |
| D46 | Paper driver (M6) | Phase 1 has no worker. A deployment advances only when its step endpoint is called; each step processes all bars available since the saved cursor. Engine state is stored on the deployment, so a restart resumes from the cursor | **Approved** |
| D47 | Kill switch scope (M6) | Kill switch blocks all new entries, checked at decision time and at fill time. Risk-reducing exits (stop, target, square-off, exit rules) still run, because blocking them would leave open positions unprotected. This deviates from the literal "block all new orders" wording in docs/08 | **Proposed, user to confirm** |
| D48 | Position and ledger model (M6) | One position per account and instrument (unique). Cash is an append-only ledger (TRADE and FEE rows, balance_after chain). Positions and realized P&L are derived from executions and checked by reconciliation | **Approved** |
| D49 | Pre-trade risk (M6) | Checks on new entries: kill switch, max order qty, max notional, max open positions (from the risk profile). Account daily loss and per-trade loss limits from the profile are not enforced in M6 (strategy-level max daily loss still applies) | **Approved, partial** |
| D50 | Data halt in paper (M6) | Processing stops before the first blocking-flag bar in range (GAP, OUTLIER, OFF_SESSION). The halt is recorded once as a risk event and does not create orders | **Approved** |
| D51 | Paper scope deferrals (M6) | Not in M6: manual order entry and cancel, replay-practice orders, global kill switch, WebSocket topics, background worker, instrument allowlist. Each is listed in the handoff | **Approved** |
| D52 | Float use in option pricing (1b-b) | Black-Scholes, Greeks and IV solver use float internally in `app/options/pricing.py` only; inputs/outputs converted at the boundary; all money, premium, P&L stay Decimal | **Approved** |
| D53 | F&O data while real files are missing (1b) | Deterministic SYNTHETIC futures/options contracts labelled in API and UI (extends D14); real bhavcopy/scrip-master files replace them per contract in 1b-c | **Approved** |
| D54 | F&O data sources (1b-c) | Parse user-supplied NSE bhavcopy (UDiFF CSV and new `FNO_BC*.DAT`, Extranet from July 2026) — no scraping; daily scrip-master snapshot for lot size/expiry; intraday broker provider chosen after verifying docs and limits (Angel SmartAPI reports false rate-limit errors and has no expired contracts) | **Approved, provider open** |
| D55 | Lot size history (1b-a) | `instrument_lot_sizes` with `effective_from`; sizing uses the lot size valid on the trade date | **Approved** |
| D56 | F&O margin + costs (1b-a) | `in_fno_margin_v1` (notional × configurable %) and `in_fno_v1` itemized cost model; both approximations, rates in config with `rates_as_of`, UI shows review caveat | **Approved, rates to review** |
| D57 | Continuous futures adjustment (1b-a) | Indicator series uses a prefix-consistent forward offset (at a roll, offset += old open − new open). Past indicator prices do not change when a later roll is added. Fills always use the raw contract. This is not classic back-adjustment. Futures and options deployments are NRML (no daily MIS square-off); equity stays MIS. An open NRML position at the end of the range is marked to market, not force-closed, unless it is expiry day. Shorts are DSL 1.1; stored 1.0 documents stay long-only | **Approved** |
| D58 | Option schema and synthetic premiums (1b-b) | DSL 1.2 adds an option selector. Stored 1.0 and 1.1 documents stay unchanged. ATM is the decision-bar underlying close, rounded half up to the configured strike step. Premiums come from Black-Scholes on that same synthetic underlying walk, not a second random walk. The chain is computed on read and not stored. Placeholder r, q, IV, and strike step live in `FNO_RATES` (`RATES_TO_REVIEW`). Short option margin is premium plus a percent of underlying notional; the premium is reserved, not credited. Long option margin is the premium. This is not SPAN. Theta is per calendar day on a 365-day year. Vega is per 1 vol point (0.01). Rho is per 1 percentage point (0.01) | **Approved, rates to review** |
| D59 | Option gap closures before 1b-c | (1) ATR and points stops, targets, and ATR trailing stops are refused on option strategies by the validator, with path-addressed errors. (2) Underlying aliases (`NIFTY 50`→`NIFTY`, `NIFTY BANK`→`BANKNIFTY`) resolve in one module, `app/fno/underlyings.py`. (3) Option backtests with a cost model other than `in_fno_v1` return 422 with `details.required`; there is no silent upgrade. The UI picks `in_fno_v1` for option or F&O strategies. (4) Chain IV is labelled `iv_source: assumed`; a round-trip test inverts chain premiums to the assumed vol. (5) Time is calendar days / 365 from the bar date to expiry; on or after expiry, time is 0, the premium is intrinsic/settlement, and the chain returns no rows past expiry. (6) A simulator test shifts bars after the decision bar and asserts the earlier trades are unchanged (no look-ahead). (7) The expiry instant is 15:30 IST on the expiry date (`expiry_instant` in `app/options/pricer.py`). Before it, time to expiry is positive; from it, the premium is intrinsic. This fixes zero premiums on expiry morning seen in the browser walk (19 Nov 09:15). | **Approved, rates to review** |
| D60 | Lot-size history gap for futures (1b-a walk) | Lot rows start 2026-11-26 (IST sync date), after the last synthetic completed session (2026-11-25). Futures backtests and futures paper steps have no lot size and are refused (422 in backtest; paper path not yet wrapped). Options are unaffected (`configured_lot_size`). Options: (1) backfill placeholder lot history earlier than the first synthetic bar, logged as a decision; (2) wait for synthetic sessions on or after 2026-11-26; (3) accept as a caveat. Decision: option 1, scoped to synthetic data. Implemented in migration `0006_lot_source_d60` (commit `48baf59`): legacy lowercase `synthetic` lot rows are removed, one SYNTHETIC series per underlying starts at the first synthetic session (2025-12-11), and `CHECK source IN ('SYNTHETIC','SCRIP_MASTER')` is added. It runs on `alembic upgrade head`, so no re-seed is needed. Options (2) and (3) are not chosen. Real NSE lot history comes with 1b-c (D54). | **Approved** |
| D61 | Option chain UI (1b-b follow-up) | Build a minimal read-only chain table in the UI now, or defer. The endpoint `GET /api/v1/fno/chain` is complete and returns `iv_source: assumed` and `rates_status: RATES_TO_REVIEW`. `docs/19` item 1 specifies the endpoint only. A UI table would show placeholder vol and rates. **Chosen: defer to after 1b-c**, when real IV inputs exist. | **Deferred** |
| D62 | Real F&O file layouts (1b-c) | Bhavcopy: UDiFF CSV and `FNO_BC*.DAT` are read from `data/fno/bhavcopy/` (user-supplied, never scraped). One column map per format in `app/fno/layouts.py`; a file whose header lacks a mapped name is refused with the missing names. The DAT delimiter is detected from the header. Contract symbols: `NIFTY-FUT-2026-11-19`, `NIFTY-OPT-2026-11-19-24000-CE`. Real rows carry `data_source` `nse_bhavcopy` (end of day) or `scrip_master`. **Unverified:** the UDiFF names and the DAT layout were not checked against an NSE sample (the NSE readme is an .xlsx that could not be read). Tests use hand-built fixtures in the same names. Scrip master: the CSV columns named in the Angel SmartAPI instrument docs. The `DDMMMYYYY` expiry and float strike are assumed, not checked on a real file. | **Approved, layouts unverified** |
| D63 | One source per series, never mixed (1b-c) | Continuous futures use real contracts only when any real FUT contract exists for the underlying (replacement, not merge); otherwise synthetic. A real series with no bars at the requested timeframe is refused, not filled from synthetic (422). Lot history uses `SCRIP_MASTER` rows when any exist for the underlying, else `SYNTHETIC`; synthetic rows stay stored and are not read. Real contracts never receive synthetic bars (provisioning and ingestion refuse); synthetic contracts never receive real bars. This changes the D60 test expectation: real lot history now replaces the synthetic series for that underlying. Option backtests still price synthetically. | **Approved** |
| D64 | Lot-size history from scrip master (1b-c) | History starts at the first capture date for each underlying. A later lot change is dated at the capture that first shows it, so earlier trade dates fail closed (`LotSizeError`). A file with two lot sizes for one underlying is refused before any write. A snapshot older than the recorded history is refused. One snapshot per date and source; a same-date rerun of the same file changes nothing. The daily job is not scheduled; run `python -m scripts.import_fno`. | **Approved** |
| D65 | Broker plumbing (1b-c, D21) | `RateLimiter` spaces calls at a given per-second rate (injected clock). `call_with_retry` backs off exponentially (0.5 s, 1 s, ...) on `TransientBrokerError` only, then raises the last error. `ResilientAdapter` wraps any `DataAdapter`. `FakeBrokerAdapter` is scripted for tests. No real broker adapter exists; the provider is still open (D54). No jitter, so retries are deterministic. | **Approved (plumbing); provider open** |





> Update this log whenever a decision changes or a proposed item is approved/rejected.
