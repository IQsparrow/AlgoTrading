# 19 — Phase 1b (F&O) Implementation Plan

Status: **approved for development**, 2026-11-25. This file is the build brief for any AI tool.
Read `AGENTS.md`, `docs/02_ROADMAP.md` (Phase 1b), `docs/07_BACKTEST_PAPER_SPEC.md`, `docs/08_RISK_SECURITY_SPEC.md`, `docs/11_DECISION_LOG.md` (D38–D51) first.

## 0. Ground rules (unchanged)

- Decimal / NUMERIC for every money, price, quantity-value and P&L field. Floats are allowed **only** inside option pricing math (see D52).
- UTC storage, IST for sessions, expiry and display.
- No look-ahead anywhere: rollover, expiry, lot size, Greeks, IV, margin all use only data known at the bar being processed.
- Data providers stay swappable behind `backend/app/data/adapters/base.py::DataAdapter`.
- Backtest and paper share the same helpers; parity tests must keep passing (D45).
- Keep `docker compose -f infra/docker-compose.yml up --build` working. After backend changes run `docker compose -f infra/docker-compose.yml restart backend`.
- Add an Alembic migration `0005_fno_1b.py` (and later `0006_...`) — never edit 0001–0004.
- All existing tests (208 backend, 76 vitest) must stay green.

## 1. Data-source findings (checked 2026-11-25)

| Need | Source | Notes |
|---|---|---|
| Daily EOD F&O (OHLC, OI, settle, strike, expiry) | NSE F&O bhavcopy | UDiFF CSV since 2024. NSE circulars NSE/MSD/74764 and NSE/MSD/75001 move the FO bhavcopy to `FNO_BCDDMMYYYY.DAT` on the member Extranet from July 2026. Public download is not guaranteed → **parse user-supplied files; do not scrape nseindia.com.** |
| Lot size, strike, expiry, token | Broker scrip-master (public download) | Snapshot daily, keep history by date. |
| Intraday options history | Broker API (Fyers / Upstox / Dhan / Angel) | Angel SmartAPI: candle limit 3 req/s but forum reports false rate-limit errors, and no expired contracts. Provider **not chosen yet**; decide in 1b-c. |
| Expired contracts | None free | Self-capture daily from now on (docs/15). |

Until real files exist, everything runs on **SYNTHETIC** F&O contracts (labelled in API + UI, same as D14).

## 2. Build order

### 1b-a — Futures, shorts, expiry, margin, F&O costs (start here)

1. **Instrument master for F&O**
   - Reuse `Instrument` (segment `FUT`/`OPT`, `underlying_symbol`, `expiry_date`, `strike`, `option_type` already exist).
   - New table `instrument_lot_sizes(instrument_id or underlying_symbol, effective_from date, lot_size)` — lot size looked up **as of the trade date**, never "current".
   - New table `instrument_master_snapshots(snapshot_date, source, sha256, row_count)` for the daily capture.
   - Synthetic generator: monthly + weekly expiries for NIFTY, BANKNIFTY and 3 stock futures, deterministic seed, labelled SYNTHETIC; futures price = synthetic underlying × small basis that decays to 0 at expiry.
   - Expiry calendar helper in `app/core` (IST, exchange holidays shift expiry to previous trading day). Make the expiry weekday configurable per underlying — do not hard-code a weekday.
2. **Lot-based sizing**
   - Quantity must be a positive multiple of the lot size; reject otherwise (risk event `LOT_SIZE`).
   - Sizing helper returns lots, then qty = lots × lot_size.
3. **Continuous futures series + rollover**
   - Rule (configurable, default): roll N=2 trading days before expiry at the 09:15 IST open of that session (`roll_days_before_expiry`). The old contract is closed and the new one opened at that open, both legs costed, recorded as `ROLLOVER` (D67). Entries are blocked the day before expiry. Futures expiry exits at the expiry-day close; options settle at 15:30 IST (D59). A roll keeps the number of lots and takes the new contract's lot (D69).
   - Back-adjusted series for **indicator calculation only**; fills always on the real contract price.
   - Rollover = close old contract + open new one, two legs, both costed. Record a `ROLLOVER` event.
4. **Expiry rules (risk engine, authoritative)**
   - Block new entries in a contract within `no_entry_days_before_expiry` (default 1).
   - Forced exit at the last bar of expiry day (`EXPIRY` exit reason), before MIS square-off logic.
5. **Shorts**
   - DSL: add `ENTER_SHORT` / `EXIT_SHORT` actions. Bump DSL schema version (old v1 strategies stay valid and long-only; immutable versions untouched — D33).
   - Validator: shorts allowed only on `FUT`/`OPT` segments and on equity intraday (MIS); reject for delivery equity.
   - Simulator + paper engine: signed position quantity; stop/target mirrored for shorts; stop still wins when both touch (D39).
6. **Margin check (pre-trade risk)**
   - Simple versioned model `in_fno_margin_v1`: margin = notional × configurable % (SPAN+exposure proxy, defaults per underlying). Document it as an approximation.
   - Block entry if free cash < required margin (`MARGIN`). Block margin at entry, release at exit; ledger rows `MARGIN_BLOCK` / `MARGIN_RELEASE`.
   - Futures P&L settles to cash on exit (daily MTM is optional; if added, `MTM` ledger rows).
7. **F&O cost model** `in_fno_v1` (new file next to `backtest/costs.py`, same `CostModel` / `CostBreakdown` pattern)
   - Itemized: brokerage (flat per order, capped), STT (futures: sell side on value; options: sell side on premium; exercised ITM options on intrinsic value), exchange transaction charges (fut vs opt rates differ), SEBI fee, stamp duty (buy side), GST on brokerage + exchange + SEBI.
   - **All rates in one config dict with a `rates_as_of` date and a "rates to review" caveat in the UI, same as D38.** Do not trust remembered rates — leave a TODO to verify against the NSE / broker charge pages.
8. **Reconciliation** (extend `paper/reconcile.py`): shorts, margin block/release, rollover legs, expiry exits must reconcile to zero difference.

API changes (see `docs/05_API_SPEC.md` style):
- `GET /api/v1/instruments?segment=FUT|OPT&underlying=NIFTY&expiry=YYYY-MM-DD`
- `GET /api/v1/fno/expiries?underlying=NIFTY`
- `GET /api/v1/fno/continuous?underlying=NIFTY&timeframe=15m&from&to`
- Backtest + paper requests accept a futures underlying with `contract_mode: "continuous"` or a specific contract id.

UI: segment chips FUT/OPT in watchlist, expiry picker, lot count field in backtest/paper forms, short markers on chart, margin + rollover rows in trade list. Also fix D44 (search-based instrument picker) because F&O adds thousands of contracts.

### 1b-b — Options

Status: implemented 2026-11-26 (synthetic only). Chain is computed, not stored. No migration. Option chain UI deferred (D61). 1b-c is not started.

Time convention (D59): time to expiry is calendar days / 365 from the bar date. On or after the expiry date the time is 0, the premium is intrinsic, and settlement applies. Intraday time is not modelled. Gap closures are recorded in D59.

1. Strike chain per underlying + expiry (`GET /api/v1/fno/chain?underlying&expiry&as_of`).
2. DSL selectors: `ATM`, `ATM+n` / `ATM-n` by strike step, `CE`/`PE`, expiry `CURRENT_WEEK|NEXT_WEEK|CURRENT_MONTH`. ATM resolved from underlying close of the **decision bar**.
3. `app/options/pricing.py`: Black-Scholes price, Greeks (delta, gamma, theta per day, vega per 1 vol-point, rho), IV solver (Newton with bisection fallback, bounded, returns `None` on no convergence). Pure functions, float internally, Decimal in/out (D52). Risk-free rate and dividend yield from config.
4. Option P&L on premium × qty; expiry settlement: ITM → intrinsic value, OTM → 0.
5. Margin for short options via `in_fno_margin_v1` (premium + % of underlying notional). Long options: premium only.
6. Tests: put–call parity, known textbook values (tolerance 1e-6), IV round trip, deep ITM/OTM edges, zero time to expiry.

### 1b-c — Real data adapters

Status: partly implemented 2026-11-26 (D62–D65). Not done: a real broker provider (D54 open), a scheduled daily job, real-data option pricing, and a browser walk on real files (none exist in the workspace).

1. `BhavcopyAdapter`: parses user-supplied UDiFF CSV **and** the new `FNO_BC*.DAT`. Column map in one place; reject unknown layouts with a clear error. Files go in `data/fno/bhavcopy/`.
2. Scrip-master importer → instruments + `instrument_lot_sizes` + snapshot row; idempotent; daily job (asyncio for now, Dramatiq later — D7).
3. CSV import for F&O intraday bars (extend `CSVAdapter` with contract columns).
4. Broker adapter interface + `FakeBrokerAdapter` for tests; real provider chosen after checking docs/limits (D54). Wrap with retry/backoff + rate limit (D21).
5. Real data replaces SYNTHETIC per contract; never mix real and synthetic bars in one series (D17).

## 3. Acceptance criteria (Phase 1b done when all pass)

- Same inputs → identical `result_sha256` (D41), including F&O runs.
- Quantities are lot multiples; lot size is the one valid on the trade date.
- All money Decimal; floats only inside `app/options/pricing.py`.
- No look-ahead in rollover, expiry, lot size, ATM selection, Greeks, IV (explicit tests that shift future data and assert unchanged results).
- Risk engine blocks: entry near expiry, margin breach, non-lot quantity, kill switch (D47).
- Paper and backtest produce identical trades on the same F&O series (parity test).
- Reconciliation passes with shorts, margin, rollover and expiry cash flows.
- Costs itemized per leg with `in_fno_v1`; UI shows "rates to review".
- Browser-verified: futures continuous backtest with one rollover, one short trade, one expiry exit; options ATM strategy backtest; paper deployment on a future.

## 4. Tests to add (per docs/10)

`test_expiry_calendar.py`, `test_lot_sizes.py`, `test_continuous_futures.py`, `test_rollover.py`, `test_shorts_simulator.py`, `test_fno_costs.py`, `test_margin_risk.py`, `test_fno_paper_parity.py`, `test_fno_reconcile.py`, `test_options_pricing.py`, `test_iv_solver.py`, `test_option_selection.py`, `test_bhavcopy_adapter.py` (fixture files in `backend/tests/fixtures/fno/`).

## 5. Handoff

After each sub-phase: update `CONTINUE_HERE.md` (repo root) status, add decisions to `docs/11_DECISION_LOG.md`, list caveats honestly (synthetic data, rates unverified, what was not browser-tested).
