# 20 — Live Paper Trading Plan (Phase 1b-d, F&O)

Status: **Build done on FakeBroker and tested (section 9). Real-login checks pending (section 7). No market-hours run yet.**
Date of research: 2026-11-26. No Flattrade endpoint was called; facts come from the public docs and public sample code only.
Decisions: D73 (sub-phase and roadmap change), D74 (provider), D75 (paper-only guardrail), D76 (design choices, proposed).

## 0. Scope (from the request)

- **Paper only.** Read live market data. Never place a real order (D75).
- **Provider for live market data:** Flattrade Pi Connect.
- **Optional later:** Dhan (DhanHQ Data API, about ₹499 + GST a month) as a second adapter for historical intraday candles. Not built now. Only the interface must allow it. Dhan was not researched in this step.
- **Phase 2 (Forex)** moves after this sub-phase (D73).

## 1. Sources read

- Pi Connect official docs (version 2.0, last updated 31 Mar 2026): https://pi.flattrade.in/docs
- Algorithmic Trading page (free API claims): https://flattrade.in/algotrading
- Official Python client repository: https://github.com/flattrade/pythonAPI
- Token setup guide: https://github.com/flattrade/pythonAPI/blob/main/token_generator/setup.md
- Token script (hash and exchange code): https://github.com/flattrade/pythonAPI/blob/main/token_generator/gettoken.py
- Client wrapper (hosts and WebSocket URL): https://github.com/flattrade/pythonAPI/blob/main/api_helper.py
- Browser login page: https://auth.flattrade.in/
- API key registration (Wall): https://wall.flattrade.in/login
- Flattrade support: support@flattrade.in, 044-61329696 / 044-35019696

## 2. Confirmed

### 2.1 Login and token

- An API key is created on Wall under Pi. The choice is "less than 10 orders per second" or "more than 10". A primary static IP is required, and a secondary is optional. The redirect URL and postback URL are registered per key. Approval is pending until Flattrade approves it. Source: [Pi docs, Introduction](https://pi.flattrade.in/docs).
- Browser login: open `https://auth.flattrade.in/?app_key=APIKEY`. The user enters the client ID (UCC), password, and PAN or DOB on Flattrade's page. The browser is then redirected to the registered redirect URL with a one-time code. The code lives only a few minutes. Source: [Pi docs, Login flow](https://pi.flattrade.in/docs).
- Token exchange: POST JSON `{api_key, request_code, api_secret}` to `https://authapi.flattrade.in/trade/apitoken`. The `api_secret` field is the SHA-256 hex digest of `api_key + code + secret`, with no separators. Confirmed in code: `hashlib.sha256(f"{api_key}{request_token}{api_secret}")` in [gettoken.py](https://github.com/flattrade/pythonAPI/blob/main/token_generator/gettoken.py).
- Response on success: `token`, `client`, `stat`, `emsg`. Source: Pi docs, Login flow.
- Password and TOTP are never handled by this app. The user logs in on Flattrade's own page (matches the user's rule).

### 2.2 Hosts, requests, errors

- REST base URL: `https://piconnect.flattrade.in/PiConnectAPI/` (changed from `PiConnectTP` per the change log). Each endpoint is a POST to `{base}/{EndpointName}`.
- WebSocket URL: `wss://piconnect.flattrade.in/PiConnectWSAPI/` (changed from `PiConnectWSTp`). Source: [Pi docs, Change log](https://pi.flattrade.in/docs) and [api_helper.py](https://github.com/flattrade/pythonAPI/blob/main/api_helper.py).
- Error shape: `{"stat":"Not_Ok","emsg":"..."}`. A dead session shows `Session Expired : Invalid Session Key`. This maps to the token-expired halt.

### 2.3 WebSocket

- Connect: send `{"t":"a","uid":...,"actid":...,"source":"API","accesstoken":...}`. Acknowledgement `{"t":"ak","s":"Ok"}`. The old `"t":"c"` / `susertoken` payload is replaced (change log).
- Touchline (LTP and top of book): send `{"t":"t","k":"NSE|22#NFO|<token>"}`. One `tk` acknowledgement per scrip, then `tf` updates with `lp`, `v`, `bp1`, `sp1`, `bq1`, `sq1`, `ft` (feed time), and others. Unsubscribe with `t:"u"`.
- Depth (five levels): send `{"t":"d","k":...}`. Acknowledgement `dk`, then `df` updates with `bp1..bp5`, `bq1..bq5`, `sp1..sp5`, `sq1..sq5`. Unsubscribe with `t:"ud"`.
- Heartbeat: send `{"t":"h"}` every 30 seconds. Reply `hk`.
- Order and position streams (`t:"o"`, `t:"p"`) exist. This plan does not subscribe to them (D75).
- Client helpers: `start_websocket(subscribe_callback, order_update_callback, socket_open_callback, socket_close_callback)` and `subscribe(['NSE|22'])` in the [README](https://github.com/flattrade/pythonAPI).

### 2.4 REST market data

| Need | Endpoint | Key fields (per docs) |
|---|---|---|
| Quote snapshot (REST fallback) | GetQuotes (`uid`, `exch`, `token`) | `lp`, `bp1..bp5`, `sp1..sp5`, `bq*`, `sq*`, `ls`, `ti`, `uc`, `lc`, `ltt` |
| Scrip search | SearchScrip (`uid`, `stext`, `exch`) | `tsym`, `token`, `exch`, `pp`, `ti`, `ls` |
| Security info | GetSecurityInfo (`uid`, `exch`, `token`) | `exd`, `instname`, `strprc`, `optt`, `ls`, `ti`, `frzqty` |
| Option chain | GetOptionChain (`uid`, `tsym` of any option or future of the underlying, `exch`, `strprc` mid, `cnt` strikes each side) | `tsym`, `token`, `optt`, `strprc`, `ti`, `ls` per strike |
| Intraday candles | TPSeries (`uid`, `exch`, `token`, `st`, `et` as epoch seconds, `intrv`) | `time`, `into`, `inth`, `intl`, `intc`, `intvwap`, `intv`, `v`, `oi` |
| Daily candles | EODChartData (`sym` e.g. `NSE:RELIANCE-EQ`, `from`, `to`) | `time`, `into`, `inth`, `intl`, `intc`, `ssboe`, `intv` |
| Exchanges and products | UserDetails (`uid`) | `exarr`, `prarr` (product codes), `orarr` |

Other confirmed facts:

- `intrv` allowed values in docs: 1, 3, 5, 10, 15, 30, 60, 120. The README also lists 240. Source: [Pi docs, TPSeries](https://pi.flattrade.in/docs) and [README](https://github.com/flattrade/pythonAPI).
- Product codes: `C` = CNC, `M` = NRML, `H` = CO, `B` = BO, `I` = MIS, `F` = MTF. Source: Pi docs, Place Order.
- Exchanges used for this plan: `NSE`, `NFO`.
- **Rate limits (confirmed):** order APIs 10 per second and 40 per minute. All other APIs 40 per second and 200 per minute. Source: [Pi docs, Order API rate limit and API rate limit](https://pi.flattrade.in/docs).
- **Cost (stated, not contracted):** the Algorithmic Trading page says "Absolutely Free", "Free access to trading & market data APIs", and zero brokerage. Source: [flattrade.in/algotrading](https://flattrade.in/algotrading).

### 2.5 Scrip master

- The docs list eight daily DOWNLOAD files: NSE Equity, NSE Equity Derivatives, NSE Index Derivatives, NSE Currency Derivatives, MCX Commodity, BSE Equity, BSE Index Derivatives, BSE Equity Derivatives. Source: [Pi docs, Scrip Master](https://pi.flattrade.in/docs).
- The file URLs and file format were not captured by the extraction (see section 3).

## 3. Not confirmed, or conflicting (resolve before build)

1. **Static IP (blocker for local dev).** The docs say the token "will be returned only if the request originates from the registered private static IP". "Private" is ambiguous. A home Mac is unlikely to have a registered static IP. Token exchange may therefore have to run from the VPS.
2. **Redirect parameter name.** The docs say `?request_code=...`. The sample [gettoken.py](https://github.com/flattrade/pythonAPI/blob/main/token_generator/gettoken.py) reads `request.args.get('code')`. Accept both, and confirm with one real login.
3. **Token expiry conflicts.** The Pi docs say the token is valid for 24 hours and cleared between 5 and 6 AM, so regenerate after 6 AM. The setup guide says "All tokens expire daily at 5:00 AM (IST)". Plan: treat the token as expired at the earlier of issue + 24 h and the next 05:00 IST. Ask support to confirm.
4. **REST body encoding.** The docs show `--data 'jData={...}&jKey=...'` in curl examples, with a JSON Content-Type header. The token call itself uses JSON. Confirm form versus JSON with one read-only call (UserDetails or GetQuotes).
5. **Scrip master details.** The download URLs, file format, column names, whether expired contracts are included, and the expiry date format (`exd`, and the `tsym` pattern) are not documented in text. The search docs describe a pattern (`SymbolName + ExpDate + F / P / C + Strike`) without a sample NFO `tsym`. Needs one real download, then `inspect_fno_file` (D62 applies).
6. **Timestamps and time zones.** TPSeries `time` is `DD/MM/CCYY hh:mm:ss`. Feed `ft`, quote `ltt` (sample `05:30:00`), and the `st` / `et` epoch base do not state a time zone. The README uses local-time epoch values. Confirm IST wall clock or UTC before storing anything (storage stays UTC).
7. **Intraday history depth.** The docs do not say how far back TPSeries goes or whether expired NFO contracts are covered. The samples show zeros (`"into":"0.00"`). Needs a test.
8. **WebSocket limits.** Maximum instruments per connection, maximum connections, reconnect behaviour, and any server idle timeout beyond the 30 s heartbeat are not documented.
9. **Depth for option strikes.** Availability of `bp`/`sp` levels for illiquid strikes is not documented. Zero levels are possible.
10. **Rate-limit scope.** Not stated whether the limit is per key or per session, or whether WebSocket messages count. The current `RateLimiter` (D65) only spaces calls per second. A per-minute sliding window (200/min) is needed.
11. **Market-data fees and limits.** Exchange data fees and any per-user subscription cap are not stated.
12. **Daily login.** Every trading day needs a fresh browser login after the 5–6 AM reset.
13. **Redirect URL per environment.** Docs: use separate API keys for test and production redirect URLs. Dev and later prod need separate keys.
14. **Holidays.** No holiday calendar in the Flattrade docs. Use `app/core/sessions`.
15. **Greeks endpoint.** GetOptionGreek computes theoretical values from a supplied volatility. It is not a market IV source. Market IV is solved from the real premium (D58 pattern).
16. **Python client.** The wrapper depends on an external package (`NorenRestApiPy`). Its source was not read. Proposed: no dependency, and a thin client over the documented endpoints (see D76).

## 4. Proposed design (pending your OK, D76)

- **Adapter.** `FlattradeMarketDataAdapter` in `app/data/adapters/`, next to the existing broker plumbing in [broker.py](backend/app/data/adapters/broker.py). Historical fetch uses the existing `DataAdapter` shape. Live feed uses a separate `LiveFeed` protocol (ticks, quotes, option chain, scrip master). The adapter exposes market-data methods only (D75).
- **Login.** `GET /api/v1/broker/flattrade/login-url` returns the auth URL built from the app key (no secret). `GET /api/v1/broker/flattrade/callback` reads the code, performs the exchange, and stores the token in memory. It logs the event without the code or token. `GET /api/v1/broker/flattrade/status` returns connected state, token issue time, expiry, last tick, and lag. It never returns the token.
- **Token storage.** Memory only (proposed). A restart needs a new login. The alternative is encryption at rest with a key in `.env`. Memory-only keeps the secret off disk and expires with the daily reset.
- **Secrets.** `FLATTRADE_API_KEY`, `FLATTRADE_API_SECRET`, and `FLATTRADE_REDIRECT_URL` go in `.env`, with empty placeholders in `.env.example`. The token and request code are redacted from logs and exception text.
- **Rate limits.** Keep the per-second `RateLimiter` for the 40/s cap. Add a per-minute sliding window for 200/min. Keep the retry on transient errors (D21 and D65). The order limits do not apply because no orders are sent.
- **Instrument master.** A morning job downloads the NFO master, runs `inspect_fno_file` to check the layout, and then runs the existing scrip-master importer (lot per contract, snapshot row, D69). Live deployments may use only contracts in today's master. `layouts.py` is updated to the real columns after the first real file (D62).
- **Live bars.** Ticks become 1-minute bars with `source=REAL` (provider `flattrade`). Higher timeframes come from `aggregate.py`. A bar is final only after its minute closes. A missing minute is a GAP flag. Real data never mixes with SYNTHETIC (D63). TPSeries may be used only to warm up history and to check our bars, labelled by provider.
- **Live prices.** Futures use the real contract LTP. Continuous mode follows the rollover rule (D67) on real contracts. Options use real LTP and best bid and ask (touchline, and depth where available). ATM comes from the live underlying at the decision bar. IV is solved from the real premium and labelled `market`, replacing `iv_source: assumed`. Only the strikes in use are subscribed.
- **Fills.** Futures fill at the next bar's open, as now. Options fill at the best ask for a buy and the best bid for a sell. Reject the fill (block with a risk event) when the quote is older than the stale limit or the spread is above the limit. Proposed defaults: stale limit 10 seconds, spread limit 2% of mid, both in config.
- **Worker.** An asyncio task inside the backend process, with one runner guarded by a lock. Reason: the in-memory token lives in the API process, so a separate Dramatiq worker would need the token. Revisit when the token moves to a shared store. It runs paper-live deployments only from 09:15 to 15:30 IST and uses holidays from `app/core/sessions`. It steps a deployment when a bar closes, saves a cursor per deployment, and resumes from the cursor after a restart. No new entries after a configurable cut-off. MIS square-off and expiry exits work as now.
- **Safety** (the risk engine stays authoritative):
  - Stale feed: no tick for N seconds stops new entries, writes a `FEED_STALE` risk event, and shows a UI banner.
  - Token expired: halts the worker, writes `TOKEN_EXPIRED`, closes the socket.
  - Kill switch per account (exists) and a global kill switch (D51 deferred it; this sub-phase needs it).
  - Daily loss limit enforced (closes the D49 gap). Per-trade loss limit too.
  - Max open positions and margin check (exists, D66). Margin figures stay approximations (D56).
  - Deployment mode `paper-live`, with a LIVE PAPER badge, separate from manual-step paper. No code path from `paper-live` reaches an order API.
- **UI.** Connect Flattrade button and status (connected, token age, last tick, lag). Start and stop a live deployment. Live P&L at mark, positions, orders, ledger, and risk events. Polling every 2 to 3 seconds.
- **Tests.**
  - Fake ticks become bars, signals, fills, ledger, and reconciliation.
  - Stale feed, token expiry and reconnect, market close, expiry day, restart mid-session.
  - No look-ahead.
  - Paper-live trades equal backtest trades on the same recorded bars.
  - The adapter has no order methods (D75), tested by introspection and by an endpoint allowlist.
  - The token never appears in logs or API responses.
  - Only today's master contracts can be deployed.
  - CI uses `FakeBrokerAdapter` replaying recorded ticks. The fixtures are hand-built from the documented format (like D62) until a real session is recorded.

## 5. Open decisions (need your answer)

1. **Static IP.** Which machine does the token exchange and feed? Option A: register the Mac's public IP (may change). Option B: run the backend on the VPS. This is a blocker for local dev.
2. **Token storage.** Memory only (proposed) or encrypted in the database?
3. **Worker.** asyncio inside the backend (proposed) or Dramatiq now?
4. **Stale and spread limits.** Confirm the proposed 10 seconds and 2%.
5. **Global kill switch.** D51 deferred it. Confirm it is built in this sub-phase.
6. **Client library.** No dependency on `NorenRestApiPy` (proposed). A thin client over the documented endpoints.
7. **API keys.** Separate keys for dev and later production. Choose "less than 10 orders per second" since no orders are placed.
8. **Dhan.** Keep only the interface, per the request.

## 6. Caveats of this step

- Research only. No code was changed, no credentials were used, and no Flattrade endpoint was called.
- Items in section 3 must be checked by a real login (static IP, redirect parameter), one read-only call (encoding, time zone), and one real scrip-master download (layout) before build.
- The Algorithmic Trading page's free-access claim does not cover exchange data fees (section 3, item 11).

## 7. Real-login checklist (you run this; no market-hours run before it)

This settles section 3 items 2, 4, 5, 6 and the static-IP item 1. Nothing here places an order.

**Before you start**

- Dev API key (separate from the production key, D76). Primary IP: this Mac's current public IP (option A, decided). Check it with `curl -s https://api.ipify.org`.
- Redirect URL registered on that key, exactly: `http://localhost:8000/api/v1/broker/flattrade/callback`.
- `.env` (never commit it): `FLATTRADE_API_KEY`, `FLATTRADE_API_SECRET`, `FLATTRADE_REDIRECT_URL=http://localhost:8000/api/v1/broker/flattrade/callback`, `FLATTRADE_EXPECTED_IP=<the registered IP>`, `FRONTEND_URL=http://localhost:5173`. Keep `LIVE_RUNNER_ENABLED=false`.
- Start the stack: `docker compose -f infra/docker-compose.yml up -d --build backend db redis`.

**Step 1 - login (settles item 2 and item 1)**

1. Sign in to the app. Click Connect Flattrade, or call `GET /api/v1/broker/flattrade/login-url` with your bearer token.
2. Log in on Flattrade's page with your own client code, password, and PAN or DOB. The app never sees them.
3. Note the query parameter name in the address bar after the redirect: `request_code` or `code`. Both are accepted.
4. Expected: the app shows "Flattrade connected for today." If it shows the IP message instead, the key's registered IP is not this machine's outbound IP. Record the IP from `api.ipify.org` and fix the key. No token is printed anywhere.

**Step 2 - scrip master (settles item 5)**

1. Set `FLATTRADE_SCRIP_MASTER_URL_NFO` to the NFO download link from the Pi docs (SCRIP MASTER section, "NSE - Index Derivatives" or "NSE - Equity Derivatives"). Restart the backend.
2. Download that file once. Run `cd backend && python -m scripts.inspect_fno_file /path/to/file`.
3. Record: the column names, the expiry text format, the trading-symbol format, and whether expired contracts are listed. Then change the names in `SCRIP_MASTER_CSV` in `app/fno/layouts.py` to the real ones. Do not guess them.

**Step 3 - read-only calls (settles items 4 and 6)**

1. Pick one current-month NFO future token from the file in step 2.
2. Call `GET /api/v1/broker/flattrade/diagnostics?token=<token>&exch=NFO` with your bearer token. It makes one GetQuotes and one TPSeries call and returns the raw fields.
3. Body encoding (item 4): the default is `FLATTRADE_BODY_ENCODING=form`. If the reply is a parameter error, set `json`, restart, and retry. Record which one worked.
4. Time zone (item 6): compare `quotes.ft`, `quotes.ltt`, and `series_first_rows[0].time` with your watch at the same moment. If they read IST wall clock, the assumption in D78 stands. If they are off by 5 h 30 min, or are UTC, stop and tell me; the one function in `app/live/clock.py` changes after that.
5. History depth (item 7): note `series_rows` and the first row's time for a 2-hour window.

**Step 4 - report back**

Send me: the parameter name from step 1, the IP result, the file layout from step 2, the encoding and time-zone results from step 3. I will then update D78 and the layouts, and we decide the market-hours run. Do not set `LIVE_RUNNER_ENABLED=true` until then.

## 8. VPS deploy note (Mumbai, D5)

The same compose file runs on a Mumbai VPS without edits. What changes is the `.env` and the keys.

- Use a **separate production API key** (D76). Its redirect URL and its registered static IP are the VPS values, not the dev ones.
- `.env`: `FLATTRADE_REDIRECT_URL=https://<your-domain>/api/v1/broker/flattrade/callback`, `FRONTEND_URL=https://<your-domain>/`, `FLATTRADE_EXPECTED_IP=<VPS public IP>`, `LIVE_RUNNER_ENABLED=true`, a strong `JWT_SECRET`.
- Check the VPS egress IP with `curl -s https://api.ipify.org` on the VPS. It must equal the registered primary IP. If the login shows the IP message, that comparison is the first thing to check.
- Run **one** backend process (D80). Do not add `--workers`. The token and the runner both live in that process.
- Deploy: `docker compose -f infra/docker-compose.yml up -d --build`.
- The compose file runs the Vite dev server for the frontend. Before this faces the internet, put a TLS reverse proxy in front of it and use a production build. That is not in this change (caveat).
- The callback's one-time code appears in the uvicorn access log. It expires within minutes and is single-use. To keep it out of the log, run uvicorn with `--no-access-log`. The compose file is not changed for this.
- Keep the host clock on NTP. Storage is UTC and sessions are IST, so the host time zone does not matter.

## 9. Build status (FakeBroker)

Done and tested with `FakeFeedTransport` and the in-memory SQLite fixtures. CI never needs the network.

| Item | Status | Where |
|---|---|---|
| 1 Feed and client | Done. Thin REST client with the market-data allowlist, login exchange, IP message, WebSocket feed with heartbeat and reconnect backoff, REST quote fallback when the feed is stale | `app/live/flattrade_api.py`, `feed.py`, `quotes.py`, `runner.py` |
| 2 Daily master | Done. Refreshed from 08:45 IST, retried after a failure. Layout not changed; waits for the real file (step 2) | `app/live/master.py`, `runner.py` |
| 3 Live bars | Done. Minute bars from ticks, final when the minute ends. A minute with no tick carries the prior close with zero volume (CARRY). A data gap truncates the series and halts with DATA_QUALITY. REAL instruments only | `app/live/bars.py`, `store.py`, `steps.py` |
| 4 Live prices | Done for futures and pinned or selected options from real premiums. ATM from the live index. Market IV helper (label `market`) is tested but not shown on any screen (chain UI deferred, D61) | `app/live/premium.py`, `market.py`, `steps.py` |
| 5 Fills | Done. Option buys at the ask, sells at the bid, refused on stale, one-sided, or wide quotes. Stop and target fills still use the level (caveat) | `app/live/fills.py`, engine hook |
| 6 Worker | Done. asyncio task inside the backend, Postgres advisory lock (lock path not exercised on SQLite), session-window checks | `app/live/runner.py`, `runtime.py`, `main.py` |
| 7 Safety | Done. Feed-stale and token halts block entries only, exits still run, global kill switch, account daily loss limit, entry cut-off 15:00 IST | `steps.py`, `controls.py`, `paper/service.py`, `paper/risk.py` |
| 8 UI | Done. Connect Flattrade, session and feed status, reconnect banner, global kill switch, live badge, deployment mode, live refresh every 3 s. Browser walk not done | `LiveFeedPanel.tsx`, `PaperPanel.tsx`, `lib/live.ts` |
| 9 Tests | Done. The live suite covers each item above, plus the no-order guard | `backend/tests/test_live_*.py` |

**Deviations and caveats (kept honest)**

1. The client and feed are `FlattradeClient`, `FlattradeFeed`, and `QuoteBook` in `app/live`. They are not a `DataAdapter` subclass. Historical fetch for Flattrade is not built; TPSeries is used only by the diagnostics route.
2. Stop and target fills on option legs use the level, not the bid. Entries and market exits use the quote (D83).
3. The per-trade loss limit is not enforced (D84).
4. Continuous live contracts are refused; live deployments use a specific contract (`validate_live_deployment`).
5. Candles have no per-row source column. The source is the instrument's `data_source` (D82).
6. Feed subscriptions only grow within a process. There is no unsubscribe yet, so a long session could exceed the feed's limit (unknown, section 3 item 8).
7. The advisory lock is a no-op on SQLite. It is not tested against Postgres in CI.
8. The layout of `SCRIP_MASTER_CSV` is unchanged. It waits for the real file (step 2).
9. The browser walk for the new UI is not done in this build.
10. The market-hours run is not done. Its scope is agreed after the section 7 results.

**Verification at code commit `2b56a75` (FakeBroker, no network to Flattrade)**

- Host: `ruff check .` rc 0. Backend `pytest` 429 passed (1 pre-existing Starlette warning). Live suite 93 passed.
- Fresh clone of `2b56a75` under `$HOME`, isolated compose project `algofresh`, ports 15433, 16380, 18000, 15173:
  - Migrations `0001` to `0007_live_1bd` applied on a clean Postgres 16. Downgrade to `0006_lot_source_d60` and upgrade back to head: rc 0.
  - `/health` returned 200 with `{"status":"ok"}`. In-container `pytest`: 429 passed.
  - Host `npm ci` rc 0 (8 npm audit findings: 5 moderate, 1 high, 2 critical; not addressed). `npm run lint` rc 0. `npm run test`: 10 files, 91 passed. `npm run build` rc 0.
  - Torn down with `down -v`, clone deleted. The dev stack was not touched.
