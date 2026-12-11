# 20 — Live Paper Trading Plan (Phase 1b-d, F&O)

Status: **Build done on FakeBroker, fixed after a browser walk with fake ticks (section 10). Real-login checks pending (section 7). The walk found a deployment that stalls after a data gap; decision D89 is needed before any market-hours run.**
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
- Touchline (LTP and top of book): send `{"t":"t","k":"NSE|22#NFO|<token>"}`. One `tk` acknowledgement per scrip, then `tf` updates with `lp`, `v`, `bp1`, `sp1`, `bq1`, `sq1`, `ft` (feed time), and others. Unsubscribe with `t:"u"` (the request table in the Pi docs). The Pi docs' curl example for the same call says `"uk"`. The code sends `u`; section 7 asks you to report the reply.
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
- **LP-02 result (I-1, 2026-12-04):** the download links are in the Pi docs page script, as public files under `https://flattrade.s3.ap-south-1.amazonaws.com/scripmaster/` (`NSE_Equity.csv`, `Nfo_Equity_Derivatives.csv`, `Nfo_Index_Derivatives.csv`, `Currency_Derivatives.csv`, `Commodity.csv`, `BSE_Equity.csv`, `Bfo_Index_Derivatives.csv`, `Bfo_Equity_Derivatives.csv`). They are CSV with the header `Exchange,Token,Lotsize,Symbol,Tradingsymbol,Instrument,Expiry,Strike,Optiontype`; expiry is `DD-MON-YYYY`; there is no tick size; no expired contract was seen in the files downloaded that day (not checked on other days). `layouts.py` was changed to this layout; the full list of differences is in `docs/19` section 6.1. The daily job downloads five of them (NSE and BSE index derivatives, NSE stock derivatives, the NSE and BSE lists) with no login.
- The file URLs and file format were not captured by the extraction (see section 3). **Resolved in I-1 (see the LP-02 result below).**

## 3. Not confirmed, or conflicting (resolve before build)

1. **Static IP (blocker for local dev).** The docs say the token "will be returned only if the request originates from the registered private static IP". "Private" is ambiguous. A home Mac is unlikely to have a registered static IP. Token exchange may therefore have to run from the VPS.
2. **Redirect parameter name.** The docs say `?request_code=...`. The sample [gettoken.py](https://github.com/flattrade/pythonAPI/blob/main/token_generator/gettoken.py) reads `request.args.get('code')`. Accept both, and confirm with one real login.
3. **Token expiry conflicts.** The Pi docs say the token is valid for 24 hours and cleared between 5 and 6 AM, so regenerate after 6 AM. The setup guide says "All tokens expire daily at 5:00 AM (IST)". Plan: treat the token as expired at the earlier of issue + 24 h and the next 05:00 IST. Ask support to confirm.
4. **REST body encoding.** The docs show `--data 'jData={...}&jKey=...'` in curl examples, with a JSON Content-Type header. The token call itself uses JSON. Confirm form versus JSON with one read-only call (UserDetails or GetQuotes).
5. **Scrip master details.** *(Resolved in I-1 except the `tsym` search pattern: URLs, format, columns and expiry format are known; see section 2.5.)* The download URLs, file format, column names, whether expired contracts are included, and the expiry date format (`exd`, and the `tsym` pattern) were not documented in text. The search docs describe a pattern (`SymbolName + ExpDate + F / P / C + Strike`) without a sample NFO `tsym`. Needed one real download, then `inspect_fno_file` (D62 applies).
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

1. Sign in to the app. Click Connect Flattrade, or call `GET /api/v1/broker/flattrade/login-url` with your bearer token. From a terminal, get the app token first (this is your app password, not Flattrade's; add `--noproxy '*'` if your shell sets a proxy):

   ```bash
   TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
     -H 'Content-Type: application/json' \
     -d '{"email":"owner@local","password":"<your app password>"}' \
     | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
   ```
2. Log in on Flattrade's page with your own client code, password, and PAN or DOB. The app never sees them.
3. Note the query parameter name in the address bar after the redirect: `request_code` or `code`. Both are accepted.
4. Expected: the app shows "Flattrade connected for today." If it shows the IP message instead, the key's registered IP is not this machine's outbound IP. Record the IP from `api.ipify.org` and fix the key. No token is printed anywhere.

**Step 2 - scrip master (settles item 5)**

1. Open https://pi.flattrade.in/docs and go to the SCRIP MASTER section. Each row has a DOWNLOAD button: use "NSE - Index Derivatives" for index F&O, or "NSE - Equity Derivatives" for stock F&O. The text I could read from that page does not show the URL behind the button, so copy the link from the button (right-click, Copy Link) and set it as `FLATTRADE_SCRIP_MASTER_URL_NFO`. Do not guess the URL. Restart the backend.
   ```bash
   curl -L -o /tmp/nfo_master.txt "$FLATTRADE_SCRIP_MASTER_URL_NFO"   # unzip first if the file is a zip
   cd backend && python -m scripts.inspect_fno_file /tmp/nfo_master.txt
   ```
2. Download that file once. Run `cd backend && python -m scripts.inspect_fno_file /path/to/file`.
3. Record: the column names, the expiry text format, the trading-symbol format, and whether expired contracts are listed. Then change the names in `SCRIP_MASTER_CSV` in `app/fno/layouts.py` to the real ones. Do not guess them.

**Step 3 - read-only calls (settles items 4 and 6)**

1. Pick one current-month NFO future token from the file in step 2.
2. Call the diagnostics route with the token from step 1 and the instrument token from step 1 (the `token` column of the NFO master, for example 35001 in the sample). It makes one GetQuotes and one TPSeries call and returns the raw fields. The parameter is `instrument_token`, not `token`, so the access log does not treat it as a secret.
   ```bash
   curl -s "http://localhost:8000/api/v1/broker/flattrade/diagnostics?instrument_token=<INSTRUMENT_TOKEN>&exch=NFO" \
     -H "Authorization: Bearer $TOKEN"
   ```
3. Body encoding (item 4): the default is `FLATTRADE_BODY_ENCODING=form`. If the reply is a parameter error, set `json`, restart, and retry. Record which one worked.
4. Time zone (item 6): compare `quotes.ft`, `quotes.ltt`, and `series_first_rows[0].time` with your watch at the same moment. If they read IST wall clock, the assumption in D78 stands. If they are off by 5 h 30 min, or are UTC, stop and tell me; the one function in `app/live/clock.py` changes after that.
5. History depth (item 7): note `series_rows` and the first row's time for a 2-hour window.

**Step 4 - report back**

Send me: the parameter name from step 1, the IP result, the file layout from step 2, the encoding and time-zone results from step 3. I will then update D78 and the layouts, and we decide the market-hours run. Do not set `LIVE_RUNNER_ENABLED=true` until then.

## 8. VPS deploy note (Mumbai, D5)

- The VPS runs the production override on top of the same base file. What changes is the `.env` and the keys.

- Use a **separate production API key** (D76). Its redirect URL and its registered static IP are the VPS values, not the dev ones.
- `.env`: `FLATTRADE_REDIRECT_URL=https://<your-domain>/api/v1/broker/flattrade/callback`, `FRONTEND_URL=https://<your-domain>/`, `FLATTRADE_EXPECTED_IP=<VPS public IP>`, `LIVE_RUNNER_ENABLED=true`, a strong `JWT_SECRET`.
- Check the VPS egress IP with `curl -s https://api.ipify.org` on the VPS. It must equal the registered primary IP. If the login shows the IP message, that comparison is the first thing to check.
- Run **one** backend process (D80). Do not add `--workers`. The token and the runner both live in that process.
- Deploy: `docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml --env-file .env up -d --build`. Do not use the dev file alone on the VPS.
- Dev and production. The dev file runs the Vite dev server, published on `127.0.0.1:5173` only. The production override (`infra/docker-compose.prod.yml`) runs no dev server, no `--reload`, and no source mounts. The frontend is the built bundle served by nginx (`frontend/Dockerfile.prod`, `frontend/nginx.conf`), which proxies `/api` and `/health` to the backend on the compose network. Only `127.0.0.1:8080` is published; db, redis and backend are not published.
- TLS. Put a host reverse proxy with TLS and your domain in front of `127.0.0.1:8080`. The TLS proxy is not part of this change.
- Owner account. After the first `up`, create the owner once on the VPS: `docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml --env-file .env exec backend python -m scripts.create_owner`. It asks for the email and the password (no echo, typed twice, at least 12 characters, at most 72 bytes) and stores only the bcrypt hash. It refuses when a user already exists. To change the password later, add `--reset-password --email <address>`; that changes that user's password and nothing else. `scripts.seed` refuses to run when `ENVIRONMENT=production`.
- Production guard. With `ENVIRONMENT=production` the backend refuses to start if `JWT_SECRET` is empty or the development default, or if any user still has the seed password `changeme`. The error names the user; fix it with `--reset-password`.
- `.env` on the VPS. `ENVIRONMENT=production` (this turns the guard on), `DEBUG=false`, a strong `JWT_SECRET` (the guard checks this setting; the app has no `SECRET_KEY` setting), and your own `POSTGRES_PASSWORD`. The example file has development values.
- The callback's one-time code is redacted in the uvicorn access log (D88). Keep access logging on; do not add `--no-access-log`. The redaction is tested with uvicorn's own formatter.
- Live gap settings (D89): `LIVE_GAP_FORCE_EXIT_MIN=5` and `LIVE_GAP_FORCE_EXIT_ON=true`, both in `.env.example`. `LIVE_RUNNER_ENABLED` stays `false` until the checklist is done.
- Keep the host clock on NTP. Storage is UTC and sessions are IST, so the host time zone does not matter.

## 9. Build status (FakeBroker)

Done and tested with `FakeFeedTransport` and the in-memory SQLite fixtures. CI never needs the network.

| Item | Status | Where |
|---|---|---|
| 1 Feed and client | Done. Thin REST client with the market-data allowlist, login exchange, IP message, WebSocket feed with heartbeat and reconnect backoff, REST quote fallback when the feed is stale | `app/live/flattrade_api.py`, `feed.py`, `quotes.py`, `runner.py` |
| 2 Daily master | Done. Refreshed from 08:45 IST, retried after a failure. Layout not changed; waits for the real file (step 2) | `app/live/master.py`, `runner.py` |
| 3 Live bars | Done. Minute bars from ticks, final when the minute ends. A minute with no tick carries the prior close with zero volume (CARRY). A data gap truncates the series and halts with DATA_QUALITY. REAL instruments only | `app/live/bars.py`, `store.py`, `steps.py` |
| 4 Live prices | Done for futures and pinned or selected options from real premiums. ATM from the live index. Market IV helper (label `market`) is tested but not shown on any screen (chain UI deferred, D61) | `app/live/premium.py`, `market.py`, `steps.py` |
| 5 Fills | Done. Option buys at the ask, sells at the bid, refused on stale, one-sided, or wide quotes. Stop and target fills use the bid or ask inside the bar (D83, shared with the backtest) | `app/live/fills.py`, engine hook |
| 6 Worker | Done. asyncio task inside the backend, Postgres advisory lock (lock path not exercised on SQLite), session-window checks | `app/live/runner.py`, `runtime.py`, `main.py` |
| 7 Safety | Done. Feed-stale and token halts block entries only, exits still run, global kill switch, account daily loss limit, entry cut-off 15:00 IST | `steps.py`, `controls.py`, `paper/service.py`, `paper/risk.py` |
| 8 UI | Done. Connect Flattrade, session and feed status, reconnect banner, global kill switch, live badge, deployment mode, live refresh every 3 s. Browser walk not done | `LiveFeedPanel.tsx`, `PaperPanel.tsx`, `lib/live.ts` |
| 9 Tests | Done. The live suite covers each item above, plus the no-order guard | `backend/tests/test_live_*.py` |

**Deviations and caveats (kept honest)**

1. The client and feed are `FlattradeClient`, `FlattradeFeed`, and `QuoteBook` in `app/live`. They are not a `DataAdapter` subclass. Historical fetch for Flattrade is not built; TPSeries is used only by the diagnostics route.
2. Option stop and target fills use the bid (long) or ask (short) inside the bar (D83). The backtest has no bid for synthetic premiums and uses the premium open with the same function. A touched level with no usable quote waits for the next bar.
3. The per-trade loss limit is not enforced (D84).
4. Continuous live contracts are refused; live deployments use a specific contract (`validate_live_deployment`).
5. Candles have no per-row source column. The source is the instrument's `data_source` (D82).
6. Subscriptions follow the deployments: a stopped or paused contract is unsubscribed on the wire, changes go out while connected, and `LIVE_MAX_SUBSCRIPTIONS` (default 100) refuses a deployment over the cap. The feed's real cap is unknown (section 3 item 8).
7. The advisory lock is a no-op on SQLite. It is not tested against Postgres in CI.
8. The layout of `SCRIP_MASTER_CSV` is unchanged. It waits for the real file (step 2).
9. The browser walk was done with fake ticks only (section 10). There is no real-data walk.
10. The market-hours run is not done. Its scope is agreed after the section 7 results and the D89 decision.
11. Pausing a paper-live deployment stops its stepping, including its exits, and a data gap from a pause leaves the deployment stuck (section 10, D89).
12. The Pi docs disagree on the touchline unsubscribe type (`u` in the table, `uk` in the example). The code sends `u`.
13. npm audit: 2 critical and 1 high findings remain, all needing a major version (section 10).

**Verification at code commit `2b56a75` (FakeBroker, no network to Flattrade)**

- Host: `ruff check .` rc 0. Backend `pytest` 429 passed (1 pre-existing Starlette warning). Live suite 93 passed.
- Fresh clone of `2b56a75` under `$HOME`, isolated compose project `algofresh`, ports 15433, 16380, 18000, 15173:
  - Migrations `0001` to `0007_live_1bd` applied on a clean Postgres 16. Downgrade to `0006_lot_source_d60` and upgrade back to head: rc 0.
  - `/health` returned 200 with `{"status":"ok"}`. In-container `pytest`: 429 passed.
  - Host `npm ci` rc 0 (8 npm audit findings: 5 moderate, 1 high, 2 critical; not addressed). `npm run lint` rc 0. `npm run test`: 10 files, 91 passed. `npm run build` rc 0.
  - Torn down with `down -v`, clone deleted. The dev stack was not touched.

## 10. Round 2: fixes from the walk, the browser walk, and the audit

**Bugs fixed** (the first four were found by the walk; 5 and 6 by review)

1. `LiveQuoteSnapshot` did not inherit `TimestampMixin`, but migration 0007 makes `created_at` NOT NULL. Every live minute write failed on Postgres and the runner stalled. The SQLite tests build tables from the models, so they never saw it. Fixed in the model. `tests/test_live_lock_postgres.py` now builds the schema from the migrations and writes a live minute with its snapshot.
2. Live futures looked up lot sizes by underlying only. The scrip master stores lot history per contract, so no entry could be placed on real data. Fixed; `test_a_scrip_master_lot_history_per_contract_is_found_for_a_live_future` covers it.
3. Loop and step exceptions were swallowed, keeping only the class name. They are now logged with a traceback.
4. A minute emitted twice in one batch hit the unique constraint. A batch now writes each minute once, the later emission wins.
5. The option window was never subscribed for option strategies, because they run on the live index and the old code skipped the window for index deployments.
6. Subscribe frames sent after connect were never sent; only the connect snapshot went out. Changes are now queued and flushed every second, and unsubscribe frames go out when a deployment stops or pauses.

**Other changes**: access-log redaction for `code`, `request_code`, `token`, `jKey`, `access_token`, `accesstoken`, and `api_secret` (D88); the diagnostics parameter is `instrument_token`; option stop and target fills at the bid or ask (D83), shared with the backtest; a subscription cap that refuses a deployment with a clear message (D87); the feed age is measured by the server clock, so the browser clock cannot skew it.

**Browser walk** (fake ticks only). `backend/scripts/live_fake_walk.py` ran its own feed and runner on a simulated IST clock at 60 times real time, against the throwaway database `algo_walk`, which was dropped afterwards. `LIVE_RUNNER_ENABLED` was not changed.
- Connect status: session connected until 2026-11-26 23:30 UTC (05:00 IST next day); feed CONNECTED; last tick 1 s ago from the server clock.
- Start: NIFTY-FUT-2026-12-31 deployed in paper-live mode, shown as LIVE PAPER with Step disabled. First entry BUY 50 at 23448.19 (10:40 IST), MARGIN_BLOCK 117,299.75, ledger reconciled with executions.
- Stop and start: pause sent `u NFO|35001#NSE|26000` and the watch count went 2 to 0; resume sent `t` for both and the count returned to 2.
- Stale feed: with ticks paused, the banner read "Feed stale: no message within the limit. New entries are blocked.", the feed showed CONNECTED (stale), and a FEED_HALT risk event was recorded. The banner cleared when ticks resumed.
- Kill switch: on wrote an INFO event "global kill switch on: new entries are blocked on every account"; off wrote the matching event.
- Entry cut-off: ENTRY_CUTOFF halt recorded at 15:18 IST.

**Finding that blocks a market-hours run (D89).** The pause opened a gap in the 1-minute bars. A DATA_QUALITY halt was recorded at 14:35 IST, and the deployment stopped advancing for the rest of the session: cursor 14:20 IST, data halt at 14:35 IST, processed 0 on every step, position still open. Stops and targets were not evaluated, and the halt never cleared. This follows D82 (no processing past a missing bar) but leaves an open position unmanaged. Not changed in this round; you need to pick an option in D89 first.

**Walk limits.** Fake ticks only. The kill-switch events were stamped with the real clock because the harness did not patch that route; the app has one clock, so this is a harness artefact only.

**Dev stack changes.** `Walk e FUT 2` `max_notional` was reset to 1,000,000 through the risk-profile API (version 1 to 2, recorded as a RISK_PROFILE event), replacing the SQL edit. The dev backend was restarted: migration 0007 is applied to the dev database; the runner is off (`owns_lock` false); `/api/v1/system/kill-switch` returns 200.

**Verification at this round** (FakeBroker and local Postgres; no Flattrade call)
- `ruff check .` rc 0. `pytest` 454 passed, 2 skipped (the two Postgres tests skip without `TEST_POSTGRES_URL`).
- Postgres tests on a throwaway database built with `alembic upgrade head`: 2 passed.
- Frontend: `npm run lint` rc 0; `npm run test` 91 passed; `npm run build` rc 0.

**npm audit** (2 critical, 1 high; none fixed, because the only fixes are major versions)
- critical `vitest` 2.1.9 (direct, dev-only). Affected below 3.2.6. The vulnerable path needs the vitest UI server listening, which `npm test` does not start.
- critical `tinypool` 1.1.1 (through vitest, dev-only). Affected below 2.1.2; there is no 1.x fix. It runs test workers only.
- high `vite` 5.4.21 (direct, dev-only). Affected at 6.4.3 and below; there is no 5.x fix. The production build is static, but the compose frontend runs the dev server on 0.0.0.0:5173, so it is reachable on the LAN while the stack runs.
- Moderate, shipped to the browser: `react-router-dom` 6.30.6. Its fix is in 7.x.
- Recommended: upgrade vitest to 3.2.6 or later and vite to a patched 6.x or later as one reviewed change, and bind the dev frontend to 127.0.0.1. Not done without your go.

## 11. Round 3: D89 live gaps, migration drift, frontend upgrade, loopback and production override

**D89 (approved and built).** Pause blocks new entries only; a held contract stays subscribed. A live gap or a missing premium bar is skipped and recorded as a `DATA_GAP` event with its length in session minutes. Processing continues from the next bar, and stops and targets use the D83 gap-through rule on that bar. A held option with no usable quote for longer than `LIVE_GAP_FORCE_EXIT_MIN` raises a `FORCE_EXIT_NO_QUOTE` alert and exits at the first usable quote (`LIVE_GAP_FORCE_EXIT_ON`, default on). The backtest keeps D50. See D89 and the D83 note in `docs/11_DECISION_LOG.md`. Round 5 (section 13) superseded two details of this paragraph: a gap is one event with start, end and minutes, and the forced exit fills at the next bar's open, not at once.

**Commits (in order)**
- `b2a4a22` feat(paper): engine skips live gaps, emits notices, runs the force-exit timer, and gates held option bars once each.
- `a2b9ea6` feat(live): steps record gaps; a paused deployment that holds a position keeps its subscription and keeps stepping for exits; the option lot lookup is a named helper keyed by contract, tested with two expiries and two lots.
- `d003845` fix(db): migration `0008_backtest_json_drift` converts six backtest JSONB columns to JSON (lossless; the downgrade restores JSONB). The lot index created in 0005 is declared on the model. `alembic check` is clean.
- `d8764c8` chore(frontend): vitest 2.1.9 to 3.2.7 (`^3.2.6`) and vite 5.4.21 to 6.4.6 (`^6.4.4`), dev dependencies only.
- `d5aa748` chore(infra): the dev frontend publishes on `127.0.0.1:5173`; the production override and the static frontend image are added.

**Verification at `d5aa748`**
- Backend: `ruff check .` rc 0. `pytest` 463 passed, 0 skipped, with the Postgres-gated tests on a throwaway database built by `alembic upgrade head` (before this round: 454 passed, 2 skipped). The migration test runs upgrade, downgrade, and upgrade with a clean compare.
- `alembic check`: no new upgrade operations (before: six JSON type changes and one index).
- Frontend: `npm run lint` rc 0; `npm run test` 91 passed; `npm run build` rc 0.
- Fresh clone of `d5aa748` under `$HOME`, isolated project `algofresh`, ports 15433/16380/18000/15173: migrations 0001 to 0008 applied, seed complete, `/health` 200, `alembic check` clean, in-container `pytest` 463 passed including the Postgres tests, frontend container `npm ci`, lint, test (91), and build rc 0. Then the production override in project `algoprod`: static `/` and an SPA route return 200 on `127.0.0.1:8080`; `/health` returns 200 through nginx to the backend; db, redis and backend publish no ports; the backend logs show no seed and no reloader. Both projects were torn down with `down -v` and the clone was deleted.
- The production frontend image was also checked standalone: nginx starts, serves the bundle, and sends `X-Content-Type-Options` and `X-Frame-Options`.

**npm audit (after the upgrade):** 5 advisories (3 moderate, 2 critical) in total. `npm audit --omit=dev` lists one: `react-router-dom` 6.x (moderate, shipped to the browser; the fix is in 7.x). The rest are dev-only, through vitest 3.2 (`tinypool`, `@vitest/mocker`). Not changed: the fixes are major upgrades.

**Open items at the end of round 3 (all closed in round 4, section 12)**
1. VPS owner account: closed by `scripts.create_owner` and the production guard.
2. Dev containers still publishing the frontend on all interfaces: closed; the dev stack was recreated from HEAD.
3. Dev file publishing db, redis and backend on all interfaces: closed; all four dev ports are on 127.0.0.1.
4. `react-router-dom` 7 upgrade: closed; the shipped audit is clean.

## 12. Round 4: owner account, production guard, dev ports, router upgrade, D89 browser walk

**Owner account and production guard.** `scripts.create_owner` (the VPS steps are in section 8) prompts for the email and the password (no echo, typed twice, at least 12 characters, at most 72 bytes) and stores only the bcrypt hash. It refuses when a user exists unless `--reset-password` is given, which changes that user's password only. With `ENVIRONMENT=production` the backend refuses to start when `JWT_SECRET` is empty or the development default, or when any user still has the seed password `changeme`. `scripts.seed` refuses to run in production. The app has no `SECRET_KEY` setting; the guard checks `JWT_SECRET`. Tests: `tests/test_production_guard.py` and `tests/test_create_owner.py`.

**Dev ports.** `infra/docker-compose.yml` publishes db (5433), redis (6380) and backend (8000) on 127.0.0.1, the same as the frontend (5173). The Flattrade callback still reaches the backend because the browser runs on the same Mac. Production publishes none of them.

**react-router-dom 7.18.7.** Clears the advisory for react-router 6.0.0 through 7.17.0. `npm audit --omit=dev` reports 0. The package is not imported anywhere in `frontend/src`, so it can be removed later. The full audit keeps 3 dev-only advisories through vitest (tinypool, @vitest/mocker); not changed.

**Dev stack.** Recreated from HEAD with `docker compose -f infra/docker-compose.yml up -d --build`. Migration 0008 is applied, `/health` returns 200, the browser login works on 127.0.0.1:5173, and the runner is off (`owns_lock` false; `LIVE_RUNNER_ENABLED` is unset, so it defaults to false).

**D89 browser walk (fake ticks).** Harness `backend/scripts/live_fake_walk.py` on 127.0.0.1:8001, with the disposable database `algo_walk`, run at `WALK_SPEED=20` so the 15:30 session covered all three cases. The UI ran on 127.0.0.1:5174 through a temporary Vite config, which was deleted afterwards. Setup used the API. One deployment per account per instrument is enforced, so the tight-stop futures deployment had its own account. Every result below was read in the UI and checked against the API, the wire log, and the candles. Times are IST.

| Case | What happened | Evidence |
|---|---|---|
| A. Pause with an open position | D1 (futures, 5% stop) was paused at 10:48 while holding 50 lots. It stayed in position and kept stepping; the cursor advanced to 13:25. A `PAUSED` HALT was recorded. The UI shows Resume after a refresh. | No unsubscribe frame on the wire; feed subscriptions 2; runner watching 2 and subscribed 2; `enabled=False`, `has_position=True`. |
| B. Feed gap mid-position | Ticks stopped for 15 real seconds. `FEED_HALT` at 11:25; `DATA_GAP` "5 session minute(s) missing before 11:30 IST" on both held deployments. The tight-stop position (D2) exited on the 11:35 bar: SELL 50 at 23,427.60, reason "stop loss hit". The first bar after the gap did not touch the stop, so the exit came on the next bar. Re-entry at 11:40. | Risk events; candles (11:35 low 23,425.98); order events. |
| C. Held option past the force-exit limit | D3 (24000 CE, 50% stop) bought 50 at 105.11 at 12:10. Ticks stopped for 25 real seconds: `DATA_GAP` "10 session minute(s) missing before 12:30 IST" on D1, D2 and D3. At 12:30 the first post-gap bar raised `FORCE_EXIT_NO_QUOTE` ("no usable option quote for over 5 min") and sold 50 at 107.75, reason "forced exit: no usable quote". The price is the bid of the bar-close quote at 12:34. | Risk events (UI and API); orders; `live_quote_snapshots`. |

**Observations and open points at the end of round 4 (items 1, 2 and 6 were decided and changed in round 5, section 13):**
1. Premium notices are noisy. D3 was created with `from_ts` 04:30 UTC, before its option was subscribed at 12:09 IST. The engine skipped each bar with no stored premium and wrote one `DATA_GAP` INFO per bar: 21 rows. This follows D89; one coalesced notice per run would be quieter. Decided: coalesce, and start at the subscription (section 13).
2. Exit quote convention. The forced exit used the first post-gap bar's close quote (the D83 convention), not the first usable minute quote. The 12:31 minute had a bid of 104.63; the exit used 107.75. Decided: the forced exit follows D39 and D45 (section 13).
3. Force alert timing. The alert fires on the first processed bar where the silence since the last usable quote exceeds the limit, so a 10-minute gap alerted at the first post-gap bar.
4. Gap-through not exercised. In these runs the first bar after a gap did not open through a stop; the gap-through rule after an outage is covered by a test only.
5. Clock. A 25-second pause at 20x was recorded as 10 session minutes; the pause alone is about 8. I did not isolate the difference.
6. UI. The open-positions and deployment tables showed instrument IDs, not symbols (fixed in round 5). The Pause label refreshed only after a reload.
7. The 500 responses in the browser console during the walk came from the Vite proxy while I restarted the harness. A token for a user that does not exist returns 401 on every route I tried.

Walk limits: fake ticks only; the walk strategies have no signal exit, so positions closed by stops; pause and gap timing are approximate. The walk used its own database and did not touch the dev database.

**Verification at `50f34bd`:** backend `ruff check .` rc 0; `pytest -q` with Postgres tests on `algo_round4_test`: 482 passed, 0 skipped. Frontend `npm run lint` rc 0; `npm run test` 91 passed; `npm run build` rc 0. `npm audit --omit=dev`: 0 vulnerabilities.

## 13. Round 5: gap events, forced-exit timing, contract names, router removal

**Gap events (D89).** A run of bars skipped for a missing option premium is one `DATA_GAP` event with its start, end and session minutes, for example "no stored premium for NIFTY-OPT-2026-12-31-24000-CE: 25 session minute(s) missing, 09:20-09:45 IST". The open run lives in the saved engine state, so a gap that spans two steps is still one event, emitted when the run ends. A bar gap in the live data is one event stamped at its start, with the same wording. For paper-live the step starts at max(`from_ts`, the first stored bar of the deployment's data), so a new option subscription records no gap for history it never watched. Tests: one event for three missing premium bars; one event across two steps; no event before the subscription (the test fails without the clamp); the bar-gap wording.

**Forced exit (D89 with D39 and D45).** `FORCE_EXIT_NO_QUOTE` is decided at the close of the first bar processed after the gap and queues a pending exit. The exit fills at the next bar's open through the live quote gate, at the bid for a long option and the ask for a short one. An open with no usable quote keeps the exit pending and raises no second alert. Tests: long fill, short fill at the ask, the gate is asked for the next bar, the waiting case, and an end-to-end outage test with distinct per-minute quotes.

**Result that differs from what you expected.** On the walk's data this rule does not give 104.63. The live gate reads the last minute quote before the fill instant, as it does for every live order (D83). The first post-gap bar was 12:30 to 12:35 IST, so the fill at 12:35 reads the 12:34 minute, whose bid was 107.75. The 104.63 bid is the 12:31 minute, the first minute after the gap, which a "first usable quote" rule would read. The change moved the order's time from 12:30 to 12:35; its price is unchanged. Getting 104.63 would need a different quote rule for forced exits only. That is not built.

**Contract names.** Positions, deployments and orders carry an `instrument` object (symbol, segment, expiry, strike, option type). The panel shows an option as `NIFTY 31 Dec 2026 24000 CE` and a future or equity by its symbol. The ID appears only when the server sent no instrument. Checked in a browser against a throwaway database.

**react-router-dom removed.** No file in `frontend/src` imports it, and the app switches views with state, not URLs. The Flattrade callback notice reads `window.location` and `history` directly. `npm audit --omit=dev` stays at 0.

**Verification at `0999c5b`:** backend `ruff check .` rc 0; `pytest -q` with Postgres tests on a fresh database: 491 passed, 0 skipped; `alembic check` clean (the new state fields are stored in the existing JSON column). Frontend `npm run lint` rc 0; `npm run test` 97 passed; `npm run build` rc 0; `npm audit --omit=dev` 0.

**Not done:** a fresh fake-tick browser walk of the new forced-exit timing and gap events. Tests cover them; the walk was not rerun.

## 14. I-2 — live feed, quotes, option chains and history (D120)

**Data-only feed switch.** `LIVE_FEED_ENABLED=false` is the default. It starts only the existing
broker-neutral `LiveFeed` and quote book; it cannot start `LiveRunner` and has no order methods.
`LIVE_RUNNER_ENABLED` also stays false.

**Session state.** `/broker/live/status` reports `connected`, issued and expiry UTC times, and never
the token. The Connections screen and top bar show not connected, connected or stale. A page is not
logged in until the owner has completed the browser login.

**Login on a phone.** The app must be on an HTTPS address, for example a TLS reverse proxy, and
that exact public address must be the redirect URL registered in the Flattrade API key. Options:
(1) same VPS/Caddy/Tailscale HTTPS, low setup, but the public link can be exposed if the router
proxy is not restricted; (2) an HTTPS tunnel, convenient for a phone but temporary and less private;
(3) a VPN only and a private HTTPS host, safest but the owner must keep the VPN connected. The app
must not handle or store the Flattrade password or one-time code. The owner completes login on the
Flattrade page and the app exchanges only the short-lived redirect code.

**Phone login reminder.** `LOGIN_REMINDER_ENABLED=false` in code and `.env.example` by default.
The reminder setting can be turned on in `.env` by the owner. Slots are 08:45, 09:10 and 09:30 IST,
fixed text is used, and Telegram is already available for alerts. No secret or redirect query is
included. `PUBLIC_APP_URL` is optional and only controls the login link. The owner confirmed
`LOGIN_REMINDER_ENABLED=true` in the I-2 request, but no `.env` value was read or changed in this
run; the setting remains off until the owner adds it to `.env`.

**Live quotes.** The instrument table is authoritative: `exchange`, `instrument_token`, segment and
symbol decide the feed key. No name or token is hard-coded. A quote has Decimal LTP/bid/ask/volume,
open interest when sent, UTC feed/received times and a stale flag. A shared reference-counted LRU
subscription manager drops the least recently viewed key at `LIVE_MAX_SUBSCRIPTIONS`.

**Option chains.** `/fno/live-expiries` comes from listed `OPT` contracts. `/fno/chain/live` uses
those strikes for the selected expiry, nearest-to-live-spot ATM, and `strikes_each_side` 1–40
(default 10). It never constructs strikes from the step. A missing leg quote stays empty. The
response includes put/call ratio, max pain and futures price when the live quote is available.

**History.** `/candles/history` returns stored bars and, if a session is logged in, fetches an older
range with TPSeries (1m/5m/15m/1h) or EODChartData (1d). A forming intraday bar is not stored.
Bars are idempotent on `(instrument_id, timeframe, ts_utc)`. Real and synthetic series keep separate
instrument sources and are never mixed.

**Not verified in this run.** No Flattrade broker connection or session was available. Real
subscription cap, quote-call limit, exchange feed fields, 5-minute bars and historical depth remain
unmeasured; the market was closed (NSE status showed closed for the weekend). No browser walk,
real login or live quote call was performed.

## 15. I-2 Part E - owner's real-session read-only walk (10-11 Dec 2026)

**Result: PARTIAL.** Login is observed; working live market data is not. Evidence was collected
against code commit `0d2b29e`. The owner logged in on both days. No code, connection setting,
order, deployment or calendar was changed. No order was placed, modified or cancelled.
No `.env` value, session token or query string was inspected. API helpers used the owner's
existing signed-in browser session without extracting its token.

The first observation was during market hours on 10 Dec; after waiting for owner input, the
screen showed 16:23 IST and NSE closed. The owner approved proceeding with live checks blocked
and one backend restart at the end. On 11 Dec the owner logged in again and requested another
check: NSE was open at 11:50 IST, but the same failures remained. No second restart was performed.

### Measured results and limits (one table)

These are observations, not provider guarantees. A failed request does not establish zero
available history or a subscription limit. All dates/times below are IST unless marked UTC.

| Check | Measurement | Result / boundary |
|---|---|---|
| Session, 10 Dec | Issued 11:09:26.368954 (05:39:26.368954 UTC); expires 11 Dec 05:00 (10 Dec 23:30 UTC) | Connections: "Flattrade connected for today", connected until next day 05:00 |
| Initial status, 10 Dec | At 11:29:08.103: 0 subscriptions, no last message, tick age null; runner lock false, watching/subscribed 0, last run null | Feed IDLE/stale; connected is not a working feed |
| Session, 11 Dec | Issued 11:49:32.700882 (06:19:32.700882 UTC); checked 11:50:27.535; expires 12 Dec 05:00 (11 Dec 23:30 UTC) | Connected again; feed IDLE/stale, 0 subscriptions, no last message/age; runner inactive |
| Reported stale/quote thresholds | Feed 10 s; option maximum age 60 s; future maximum age 15 s | Status values, not measured broker limits |
| NIFTY 50 quote | 10 Dec: 970 ms; 11 Dec: 426 ms | Both 502 BROKER_REQUEST_FAILED; no LTP, feed timestamp or tick age obtained |
| BANKNIFTY quote | 10 Dec: 424 ms; 11 Dec: 390 ms | Both 502, same broker error |
| Nearest real NIFTY future quote | Expiry 29 Dec 2026; 10 Dec: 254 ms; 11 Dec: 365 ms | Both 502, same broker error; not a synthetic future |
| ATM CE | ATM selection requires a usable spot price; none obtained | Not verified; did not guess an ATM strike or subscribe arbitrary options |
| Subscription count after the 3 quote attempts, 10 Dec | 3 local feed subscriptions; state still IDLE, last message age null; runner watching/subscribed 0 | 0 demonstrated streaming symbols; broker cap and configured effective cap not measured; no cap stress test |
| Watchlist screen, 10 Dec | Existing saved list: 2 entries (BANKNIFTY, FINNIFTY); 0 quote-labelled elements and 0 tables | Instrument picker, no visible LTP/bid/ask/tick-age fields; list left unchanged |
| NIFTY nearest weekly chain | 15 Dec 2026 selected; 18 listed option expiries; width control 10 strikes each side; underlying metadata step 50, future lot 65 | Live mode 422: "no live index data yet for this underlying"; 11 Dec API retry 351 ms |
| Chain output | No chain rows rendered | Actual strike span, futures price, PCR, max pain and empty-leg count not verified; do not report them as zero |
| Diagnostics button, 10 Dec | Click Settings > Connections > Flattrade > Diagnostics: HTTP 422 | "Field required"; required instrument parameter is not supplied by the button |
| Parameterized diagnostics | Real current-month future on NFO; 10 Dec 818 ms; 11 Dec 298 ms | Both 502 at GetQuotes, before timestamp/series evidence; working body encoding not confirmed |
| Broker history, real NIFTY future, 10 Dec | Intraday request 1 Dec 09:15 to 10 Dec 15:30; daily request 10 Dec 2025 09:15 to 10 Dec 2026 15:30; limit 10,000 | 1m 531 ms, 5m 409 ms, 15m 243 ms, 1h 140 ms, 1d 245 ms: all 502; no depth established |
| Broker 1h repeat, 10 Dec | Same range twice: 140 ms then 147 ms | Both errored; duplicate-bar behaviour not verified |
| Broker history, real NIFTY future, 11 Dec | Intraday request 1 Dec 09:15 to 11 Dec 11:45; daily request 11 Dec 2025 09:15 to 11 Dec 2026 11:45; limit 10,000 | 1m 118 ms, 5m 250 ms, 15m 311 ms, 1h 125 ms, 1d 247 ms: all 502 |
| Broker 1h repeat, 11 Dec | Same range twice: 125 ms then 130 ms | Both errored again |
| Cached NIFTY 1m, 10 Dec | 5,250 bars; 19 Nov 2026 09:15 to 8 Dec 15:29; 997 ms | Stored-only read, not broker depth; next_from null |
| Cached NIFTY 5m, 10 Dec | 1,050 bars; 19 Nov 09:15 to 8 Dec 15:25; 651 ms | Stored-only read, not broker depth; next_from null |
| Cached NIFTY 15m, 10 Dec | 350 bars; 19 Nov 09:15 to 8 Dec 15:15; 396 ms | Stored-only read, not broker depth; next_from null |
| Cached NIFTY 1h, 10 Dec | 98 bars; 19 Nov 09:15 to 8 Dec 15:15; 350 ms | Stored-only read, not broker depth; next_from null |
| Cached NIFTY 1d, 10 Dec | 254 bars; 18 Dec 2025 00:00 to 8 Dec 2026 00:00; 251 ms | Stored-only read, not broker depth; next_from null |
| Cached timestamp conversion | Intraday first 19 Nov 03:45 UTC = 09:15 IST; daily first 17 Dec 2025 18:30 UTC = 18 Dec 00:00 IST | Cached conversion only; cannot establish Flattrade's raw timestamp timezone |
| Cache provenance, read-only DB transaction | Successful synthetic ingestion: 1m 3,750, 3m 1,250, 5m 750, 15m 250, 30m 130, 60m 70, 1d 250 rows; failed synthetic jobs 0 rows in each timeframe | Current instrument says scrip_master, but these ingestion jobs are synthetic; no broker import was attempted into that spot series |
| Cached 1h repeat | Same stored-only range ending 8 Dec 15:30: 547 ms then 154 ms; 98 rows and 98 unique timestamps on each read | No error/duplicates for cached reads only; next_from null |
| Read before cached start | 1m/5m/15m/1h before 19 Nov 09:15; 1d before 18 Dec 2025 00:00 | 0 rows, next_from null; 565/340/326/252/73 ms respectively; API cache boundary clean, chart scrolling not exercised |
| Telegram reminder | Owner answered "8.15" on 10 Dec | Date/timezone, count, 08:45/09:10/09:30 arrivals and content safety not confirmed; follow-up interrupted |
| Single backend restart | Stop approved PID 15292 at 10 Dec 16:29:39.7824897 (10:59:39.7824897 UTC); health 200 at 16:30:03.1140482 | Approximately 23.332 s stop-to-health observation; replacement PID 12200, loopback 127.0.0.1:8000 |
| Post-restart state | At 16:30:03.192: connected false, issue/expiry null, subscriptions 0, feed IDLE/stale, runner lock false and no last run | Expected in-memory session loss; owner subsequently logged in on 11 Dec |
| Restart reminders | No Telegram delivery observation available | Duplicate reminder count not verified; no claim of zero |
| Safety switches | Replacement process explicitly launched with LIVE_RUNNER_ENABLED=false, MT5_ORDERS_ENABLED=false, MT5_BOTS_ENABLED=false | LIVE_FEED_ENABLED and LOGIN_REMINDER_ENABLED not overridden or inspected; no order used to test switches |
| Checks at unchanged code commit | Backend 1,514 passed, 6 skipped, 761.95 s; ruff rc 0; mypy rc 0 (203 files); frontend lint/tsc/build rc 0 | Postgres-gated tests not run; no bridge/schema change |
| Frontend runtime check | Node 26.14.0: initial 20 failed/86 passed files, 264 failed/819 passed tests, 103.77 s; process-only --no-experimental-webstorage retry: 106 files, 1,083 tests passed, 105.73 s | No code/config edit; initial storage compatibility fault documented |
| Build warning | Main bundle 1,032.60 kB (gzip 325.03 kB), warning threshold 500 kB | Build succeeded; no optimisation in this task |

### Faults and reproduction for I-2F (not fixed here)

1. **Connected but IDLE/stale.** Settings > Connections > Flattrade after owner login:
   session connected but feed has no message; top banner "Feed halt: no message within the
   limit. New entries are blocked." Reproduced during market hours on both days. Cause not
   established by reading switches; feed configuration was deliberately not changed.
2. **Quote and history request encoding failure.** In the signed-in browser, call the existing
   read-only instrument quote helper for the three real instruments above, or history helper for
   the real current-month future. GetQuotes, TPSeries and EODChartData each return 502 with
   "Invalid Input : jData is not valid json object." Reproduced on both days. No alternative
   encoding, address, credential or source was tried.
3. **Diagnostics UI missing input.** Settings > Connections > Flattrade > Diagnostics returns
   422 and displays only "Field required". Parameterized read-only diagnostics also fails 502,
   so LP-03's encoding/timezone/history acceptance remains blocked.
4. **Live option chain unavailable.** Markets > Option chain > Live > NIFTY > 15 Dec 2026,
   width 10 each side: 422 "no live index data yet for this underlying", with Retry and no
   chain table. Repeated polling produced further 422s; API re-check on 11 Dec also failed.
5. **Watchlist does not display live quotes.** Markets > Watchlist renders saved/search
   instrument buttons, not quote prices or tick ages. No list edits were made.
6. **Spot history provenance mismatch.** Stored-history read of NIFTY 50 returns the cache
   above while instrument metadata says scrip_master. A read-only ingestion-job check shows
   synthetic provenance. Do not call this broker history. The spot chart and broker import
   into this series were intentionally avoided to prevent extending/mixing synthetic data.
7. **Other observed warnings/errors.** Connections console included hourly groups of 401s
   at approximately 12:09, 13:09, 14:09, 15:09 and 16:09 IST on 10 Dec; the app remained signed
   in, so no authentication failure was claimed. During the planned backend downtime the
   Watchlist console logged transient 500s between 16:29:41 and 16:29:58; health recovered.
   Shell warned that the holiday calendar is not entered. Test/build warnings are in the table.

### Not verified

- Streaming updates for all four requested instruments, a correctly selected ATM CE, tick
  ages, subscription cap, provider rate limits and quote depth.
- Actual chain strike span, futures price, PCR, max pain and empty-leg count.
- Real NIFTY spot history at all five timeframes, broker maximum depth, raw IST versus UTC
  timestamps, successful history body encoding, real-history repeat idempotency and chart
  scroll exhaustion. Cached reads and failed future requests are not substitutes.
- Telegram delivery at the three slots, interpretation/content of the owner's "8.15"
  observation, secret-free message contents and duplicate reminders after restart.
- Redirect parameter (forbidden query inspection), full checks with Postgres-gated tests,
  bridge walk/compile (not relevant to code changes here).

### Safety disclosure

An existing native launcher file was inspected during restart preparation and its embedded
database credential appeared in tool output. It is not repeated here; the owner should rotate
that credential and remove it from the launcher. No `.env` values, Flattrade session token or
query string appeared. Subsequent launcher reuse kept connection values internal and did not
print them. No screenshot containing a secret was taken. No faults were fixed in this task.

## 16. I-2F - fixes for the I-2 review and the Part E walk (12 Dec 2026)

Built on the Mac by Claude (owner asked to fix here); not yet walked on the real session.

| Fault (section 15) | Fix | Tests |
|---|---|---|
| 2. Every REST call 502 "jData is not valid json object" | `flattrade_api._post` sends the raw text `jData=<compact json>&jKey=<token>` with no form encoding and no content type, exactly as Flattrade's own client (`NorenRestApiPy`, `requests.post(url, data=payload_string)`). httpx had URL-encoded the JSON (`%7B`, `%22`). `FLATTRADE_BODY_ENCODING=json` stays as the other option | `test_live_client.py::test_form_body_is_raw_json_text_not_url_encoded` (fails on the old code) |
| 1. Feed IDLE after login | IDLE is the state before the feed loop ever runs, so the process did not start it. `LIVE_FEED_ENABLED=true` must reach the backend process (check the launcher). The status now says why (`feed.running`, `feed.reason`), and a feed supervisor (`runtime.run_feed_supervisor`) also starts the feed of a runtime rebuilt after a live-connection change, which before stayed IDLE | `test_live_feed_supervisor.py` |
| 3. Diagnostics 422 | The button sends an instrument: a picker that starts on the NIFTY current-month future | `Connections.test.tsx` |
| 4. Live chain 422 "no live index data" | The chain subscribes the index on demand and makes one REST quote; with no price at all it answers 503 `NO_PRICE_YET` with `retry_after_seconds`, and the screen waits and retries by itself. Futures price = nearest future expiring on or after the option expiry. OI change from the previous-close OI (`poi`), null when unknown. Strikes past the subscription cap are filled by budgeted REST quotes (10 per request, 3 s, 60 per minute shared); each leg has its quote age. The screen shows future, PCR and max pain, and OI change and quote age per strike | `test_i2f_live_chain.py`, `test_live_chain.py`, `OptionChain.test.tsx` |
| 5. Watchlist has no prices | LTP, bid/ask and tick age per saved row, polled every 2 s while visible; "—" when unknown. Change is "—" until the quote route returns a previous close | `Watchlist.quotes.test.tsx` |
| 6. NIFTY spot history is synthetic | `/candles/history` moved to `app/data/broker_history.py`: one stored timeframe ("1h" stored as "60m"), the broker asked only for missing ranges, every load recorded as a `flattrade` ingestion job, broker bars refused (422) into a series holding synthetic bars, `source` label in the answer, paging with `next_from`/`next_to` that ends, stored bars plus `connected: false` when not logged in. Owner-only `DELETE /candles/synthetic` clears synthetic bars from a real instrument so real history can load. Daily bars via EODChartData with unix-second strings; intraday via TPSeries with `ordersource: API`; volume from `intv` | `test_broker_history.py` (18) |
| 7. Hourly 401s | The access token lasts 60 min; polls went out with the expired token first. The client now renews 2 min before expiry and shares the new token with other tabs | `session.test.ts` |
| Review: reminder in memory | Sent slots are stored per IST day (table `login_reminder_sends`, migration 0025). A slot sends only within 10 min after its time; a restart or late start never resends; nothing on non-trading days or when connected; "connected" once, only after a reminder; the link has no query string | `test_i2_login_reminder.py` (21) |
| Review: subscriptions | Named holders; a key another screen holds is never dropped; at the cap the new key is refused with a message; chain and quote route share one manager | `test_i2_quote_subscriptions.py` |
| Review: session state | Connections and the India header show connected until / expired / not logged in, with the feed reason; chain, watchlist and paper panel show a log-in note and resume after login | `HeaderBar.test.tsx`, `brokerSession.test.ts` |
| Node 26 test runs | A vitest setup file restores a working localStorage when Node's experimental global one is broken | `src/test/storage.test.ts` |
| Launcher password | The launcher is a VPS-only file; the rule is now in the `vps-windows` skill. The owner moves `DATABASE_URL` to `.env` and changes the database password | - |

Checks on the Mac: backend 1,582 passed, 7 skipped (Postgres-only), ruff and mypy clean; frontend lint, tsc and build clean, vitest 110 files / 1,113 tests.

**Not verified (needs the VPS, a login and market hours):** the real GetQuotes / TPSeries / EODChartData answers with the new body; the feed reaching CONNECTED with ticks; the real chain, future, PCR and max pain; real history depth and timestamp zone (LP-03); `poi` and daily `time` field formats; Telegram reminder delivery; Node 26 itself; the screens in a browser at 1440 and 390 px. Open: the live runner still subscribes the feed directly, outside the subscription manager.

