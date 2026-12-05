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

## 6. I-1: all F&O underlyings and all indices from the broker's files (D119)

Before: five underlyings were hard-coded in `app/fno/underlyings.py` and ten indices in `app/data/universe.py`. Now both come from the broker's public contract files. Paper only; nothing here logs in to a broker or sends an order, and `LIVE_RUNNER_ENABLED` is unchanged.

### 6.1 Files (LP-02, file part of LP-04)

The links are on the Pi docs page (`pi.flattrade.in/docs`, Scrip Master), read from its page script; they are plain downloads under `https://flattrade.s3.ap-south-1.amazonaws.com/scripmaster/`. Imported: `Nfo_Index_Derivatives.csv`, `Nfo_Equity_Derivatives.csv`, `Bfo_Index_Derivatives.csv`, and the index lists `NSE_Equity.csv` and `BSE_Equity.csv`. Not imported: `Bfo_Equity_Derivatives.csv` (the same stocks on BSE; out of scope), currency and commodity files. The links are settings (`FNO_MASTER_URL_*`); an empty value turns that file off.

**Layout result.** The real layout did not match `SCRIP_MASTER_CSV` (which had been written from another broker's documentation):

| | Old guess | Real file |
|---|---|---|
| columns | `exchange_token, tradingsymbol, name, expiry, strike, tick_size, lot_size, instrument_type` | `Exchange, Token, Lotsize, Symbol, Tradingsymbol, Instrument, Expiry, Strike, Optiontype` |
| instrument | `FUT`, `CE`, `PE`, `EQ` | `FUTIDX`, `FUTSTK`, `OPTIDX`, `OPTSTK`; `INDEX`, `EQ`, `BE`, `UNDIND` in the lists |
| underlying | `name` | `Symbol` (`Tradingsymbol` is the contract, for example `NIFTY08DEC26C24000`) |
| expiry | `26NOV2026` | `26-NOV-2026` |
| strike | `-1` on a future | `-0.01` on NFO futures, `0` on BFO futures; `XX` or empty right |
| tick size | a column | **not in the file** (the 0.05 instrument default stays, unverified) |
| exchange | `NSE` | `NFO` or `BFO` (stored as NSE and BSE, sent as NFO and BFO) |

Other facts found on the real files (downloaded 2026-12-04): all rows parse, no duplicate contracts; stock symbols can hold `-` and `&` (`BAJAJ-AUTO`, `M&M`, `GVT&D`, `NAM-INDIA`); several stocks have two lot sizes across expiries (HDFCBANK 650 and 750, TCS 225 and 250), so a lot size is per expiry and "today" is the nearest future's; SENSEX is 20 then 25. In the NSE list, the INDEX row of an F&O index has the derivative key in `Symbol` and the display name in `Tradingsymbol` (NIFTY / "Nifty 50", token 26000); MIDCPNIFTY has no INDEX row (its index is "NIFTY MID SELECT", token 26074, linked by a named override) and NIFTYFPI only matches "Nifty FPI 150", listed twice with two tokens (left unlinked; the repeat is reported). India VIX is token 26017. The NSE list holds two exchange test indices. The BSE list has only four indices (SENSEX, SENSEX50, BANKEX, FOCIT) and about 116 junk rows with exchange `NULL`.

### 6.2 What was built

- `app/fno/scrip_master.py`: parsers for the derivatives files and the lists, bulk import, per-kind snapshot digest. A file that mixes kinds is refused.
- `app/fno/master_files.py`: download (https only, time and size limits, a one-file zip is opened), import per file in one transaction, `fno_master_imports` log (status, reason, sha256, counts), the daily job (08:30 IST, retry after 30 minutes, never raises) and `refresh_all`. A file under half the size of the last good one is not trusted.
- `app/fno/indices.py`: the lists become IDX instruments with broker tokens; placeholder rows are adopted; India VIX and test indices are `tradable = false`.
- `app/fno/underlyings.py` and table `fno_underlyings` (migration `0024`): key, kind, segment, spot link, aliases, active flag, strike step, expiries from the contracts, first and last seen. Not in a complete new file means inactive, not deleted. The five old names stay as a labelled offline sample (`source = synthetic_sample`), the only names with synthetic data.
- Routes: `GET /fno/underlyings` (search, kind, exchange, active, paging), `GET /fno/underlyings/{key}` (lot today, per-expiry lots, expiries, strike step, spot instrument), `GET /fno/master`, `POST /fno/master/refresh` (owner). `expiries`, `continuous`, `live-expiries` and `chain/live` accept any active underlying; the as-of synthetic `chain` accepts the sample names only and says so. `/instruments` now returns `tradable` and the token, and `q` also matches the name.
- Screens: one `UnderlyingPicker` (search, Indices and Stocks, NSE and BSE), a segment filter with Indices in the instrument picker, "not tradable" tags, and a "Contract files" card with last import, counts, digest and "Refresh now" on the Connections screen.

### 6.3 Rules kept

- Lot size, expiry and strike are never guessed: an unknown or inactive underlying, a name with no spot token, or a name with no listed options (no strike step) is refused. Lot-size history rules (D55, D69) are unchanged.
- The strike step is derived: from the nearest expiry that lists three strikes, the smallest gap that most strikes in the middle half of the chain repeat, otherwise the most common gap (tie: the smaller). This matters for stocks such as INFY, whose chain has extra off-grid strikes (gaps 14 and 6 on a grid of 20).
- Margin and the other per-name rates (`app/fno/rates.py`) keep their documented `DEFAULT` class; a new underlying falls back to it, and the rate sets (D97) can add a per-name entry.
- The live index token comes from the underlying's spot instrument. A deployment whose underlying has no spot token is skipped by the runner's watch and reported by its own step; the others keep running.
- The runner's own 08:45 refresh (`refresh_scrip_master`) still works and now also updates the underlyings.

### 6.4 Not verified

Tick size per contract; margin per name; the file's behaviour on holidays or on a day it is empty; BSE stock derivatives; the strike-step rule against the exchange's published steps for every name; the MIDCPNIFTY override; whether the S3 links stay stable (a failed download shows its reason on the screen and changes nothing).

## 7. I-2 — review fixes and live data

- Real data wins. `source=scrip_master` makes every route and run use the listed contracts and lot
  history. `source=synthetic_sample` is used only for an explicitly sample/synthetic run and stays
  labelled in the result. A real run never falls back to a placeholder lot.
- The watchlist's first-use seed is a fixed named list (NIFTY 50, NIFTY BANK, NIFTY FIN SERVICE,
  NIFTY MID SELECT, SENSEX and INDIA VIX), matched exactly and retaining only names that exist.
  PaperPanel and initial chart selection look up NIFTY 50 exactly.
- Contract-file downloads use HTTPS for every redirect and leave the stored data untouched on
  failure. The 08:30 run that is unchanged is retried once at 09:05 IST on a trading day.
- The live feed switch and login-reminder settings are documented and default false. They do not
  place, modify or cancel an order.
- Live quotes use each instrument's own token/exchange, not a name table. The subscription manager
  is reference-counted and LRU-capped.
- Live option chains use the contracts and expiries from the file. The chain width is configurable
  from 1 to 40 strikes on each side. Missing quote fields stay empty.
- History is on demand, paged, UTC and closed-bar-only. TPSeries supplies intraday ranges and
  EODChartData supplies 1d; stored rows are unique on instrument/timeframe/bar-open.

