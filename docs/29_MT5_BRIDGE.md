# 29 — Forex through a broker: the MT5 bridge (D112)

**Owner request (2026-11-28):** Forex should work like the Indian side: connected to the owner's
broker, showing that broker's instruments (pairs, indices, metals, oil), with live prices and
trading by hand and by bot. The owner's brokers are Vantage and JustMarkets. Neither publishes a
trading API for normal client accounts, so the connection goes through the MT5 terminal.

This **replaces the direction** of `docs/17` ("simulation only, no broker") and of D105 for
everything that needs a broker. What `docs/17` built stays in use where noted in section 7.

## 1. Shape

```
MT5 terminal (Windows PC now, a VPS later)            This app (the Mac now, a server later)
┌───────────────────────────────┐   outgoing HTTPS/HTTP   ┌──────────────────────────────┐
│ AlgoBridge.mq5 (Expert Advisor)│ ─────────────────────▶ │ /api/v1/mt5/bridge/*          │
│  reports: account, symbols,    │   every 0.25–1 s        │  stores state, queues orders  │
│  quotes, positions, orders     │ ◀───────────────────── │  after the risk checks        │
│  carries out: queued orders    │   reply to each call    └──────────────────────────────┘
└───────────────────────────────┘
        │ the terminal's own connection
        ▼
   broker's MT5 server (Vantage, JustMarkets, any MT5 broker)
```

- The bridge only makes **outgoing** calls. Nothing connects into the terminal.
- The MT5 login and password stay in MT5. The app never sees them.
- One bridge works for every MT5 broker, because it talks to the terminal, not to the broker.
- One MT5 account = one **connection** in the app (like a broker connection on the Indian side).
  Two accounts mean two terminals (or two charts in one terminal per account) and two connections.

## 2. Safety rules (not negotiable)

1. **Demo only until the owner decides otherwise in writing here.** The bridge reports the
   account's trade mode on every call. The app refuses to queue any order for an account that is
   not a demo account, and the bridge itself refuses to carry out an order on one. Both checks
   must exist; neither is enough alone.
2. **The app decides, the bridge obeys limits too.** Every order passes the app's checks first
   (largest size, daily loss limit, kill switch, symbol allowed). The bridge has its own hard
   limits as inputs (largest lots per order, largest open positions) that the app cannot raise.
3. **Nothing fires late.** Every queued order carries an expiry of a few seconds. The bridge
   drops an expired order and reports it. If the bridge was offline, queued orders are cancelled,
   never replayed in a burst.
4. **Exactly once.** Every order has an id the app creates. The bridge writes it into the MT5
   order comment or magic number and never carries out the same id twice.
5. **A pairing token** identifies the bridge. Only its hash is stored; it is shown once and can
   be rotated or revoked. It travels in the request body (not the URL) and never appears in logs.
6. **Outside text is data.** Symbol names, broker names and error text from the terminal are
   stored and shown as plain text and never used to build commands or queries.
7. **Stops live at the broker.** A stop loss and take profit are sent with the order so the
   position is protected on the broker's server even when the bridge or the app is offline.

## 3. Network

- The MT5 device must reach the backend's address. Development: MT5 on a Windows PC, the app on
  the Mac, on the same network or a private network such as Tailscale.
- The backend listens on this Mac only by default. To accept a second device, set
  `BACKEND_BIND_ADDR` in `.env` to the Mac's address on that network (never `0.0.0.0` on an
  untrusted network) and restart the stack. See section 8.
- Across the public internet the address must be HTTPS. On a private network plain HTTP is
  acceptable because the network encrypts the traffic.
- **Same machine (verified 2026-12-03):** when MT5 and the backend run on one Windows PC, the
  bridge calls `http://127.0.0.1:8000`. The backend keeps its default bind address, nothing
  leaves the PC, and plain HTTP is fine. This is the setup used for steps 0 and 1 on the owner's
  PC.
- In MT5: Tools → Options → Expert Advisors → "Allow WebRequest for listed URL" → add the
  backend's address. The bridge shows a clear message when this step is missing.

## 4. Steps

| Step | What it adds | Done when |
|---|---|---|
| **0. Connection test** | Pairing, a check-in call carrying account facts and one price, a status view | The owner's terminal shows "connected" and the app shows the demo account. **Verified 2026-12-03** on a JustMarkets demo account (check-ins about 15 ms) |
| **1. Read-only** | Symbol list with each symbol's real settings (digits, contract size, tick value, lot limits, trading hours, swap), live quotes for watched symbols, price-history download into the candle store, positions, orders, account history | The Forex screens run on the broker's symbols and real prices. **Backend and bridge built (section 10); checked on the demo terminal 2026-12-03; the Forex screens offer the broker's symbols first (section 11)** |
| **2. Trading by hand (demo)** | Order ticket: market, limit and stop orders, stop loss and take profit, modify, partial close, close all; rules 1–4 and 7 of section 2 | An order placed in the app appears in MT5 and its result returns to the app. **Built and walked on the demo account 2026-12-03 (section 12)** |
| **3. Bots (demo)** | Strategy rules on live closed bars, several bots at once, sending orders through the same path (Telegram and webhook signals are not part of this step) | A deployment on an MT5 symbol trades on the demo account. **Built (section 13); walked on the demo account 2026-12-04** |
| **4. Tools** | Risk-based sizing from the stop, trade manager (breakeven, trailing, profit in steps), price-level rules, bracket orders, journal across brokers | Agreed one by one with the owner |

Each step is useful alone and is verified on the owner's demo account before the next starts.

## 5. What cannot be verified without the owner

The bridge is MQL5 code. It cannot be compiled or run in this repository's test setup. The
backend is tested with a stand-in bridge (`backend/tests/mt5_fake_bridge.py`) that makes the same
calls. The real bridge is compiled in MetaEditor (the log must show 0 errors and 0 warnings) and
checked on a demo account; each step in section 4 lists what to look for.

## 6. Step 0 contract

Bridge call, about once a second, no app login (the token identifies it):

`POST /api/v1/mt5/bridge/check-in`
```json
{"token": "…", "bridge_version": "0.1.0",
 "terminal": {"build": 4000, "connected": true, "trade_allowed": true, "company": "…"},
 "account": {"login": "12345678", "server": "…", "name": "…", "currency": "USD",
             "trade_mode": "demo", "leverage": 500, "balance": "10000.00", "equity": "10000.00"},
 "quote": {"symbol": "EURUSD", "bid": "1.08012", "ask": "1.08020", "time_msc": 1795850000000, "digits": 5}}
```
Reply: `{"ok": true, "server_time": "…", "connection_id": "…", "orders": []}` (`orders` is always
empty in step 0). Money and prices are **strings**; the bridge formats them with the symbol's
digits and never sends a float. `trade_mode` is `demo`, `contest` or `real`.
Errors: `401` unknown or revoked token; `422` malformed body; `429` calling too often.

App routes (login needed, own data only), base `/api/v1/mt5`:

| Method and path | Returns |
|---|---|
| `GET /connections` | `{items:[connection]}` |
| `POST /connections` `{label}` | `201 {connection, token}`; the token is shown once |
| `POST /connections/{id}/token` | `{token}`; the old token stops working |
| `DELETE /connections/{id}` | `204` |

`connection` = `{id, label, state: "never_seen"|"online"|"offline", last_seen_at, bridge_version,
is_demo, account:{login, server, name, currency, trade_mode, leverage, balance, equity}|null,
terminal:{build, connected, trade_allowed, company}|null, quote:{symbol,bid,ask,time_msc,digits}|null,
orders_allowed:false, orders_note}`. `state` is `online` when the last check-in is under 10 seconds
old. `orders_allowed` is always false in step 0 (from step 2 it follows section 12.7).

## 7. What happens to the earlier Forex work

- **Kept as is:** pip and lot maths, the cost model, session hours, the Forex backtest and the
  sweep, the calculators, the chart with bid and ask.
- **Changes in step 1:** the pair list comes from the connected account's symbols; the seven
  built-in pairs stay only as an offline sample. Real price history from MT5 becomes the data
  source for backtests (`fx_mt5`), and synthetic prices stay only for tests and offline use.
  Symbol settings come from the broker instead of the built-in table.
- **Superseded:** D105's "no Forex paper trading". Practice trading happens on the broker's demo
  account through the bridge.

## 8. Owner steps for step 0

1. In the app: Forex → MT5 → New connection (screen MT5-01), and copy the token.
2. On the Mac: find its address on the network shared with the Windows PC, set
   `BACKEND_BIND_ADDR=<that address>` in `.env`, run `make up`.
3. On the Windows PC: copy `mt5/AlgoBridge.mq5` into the terminal's `MQL5/Experts` folder, open
   it in MetaEditor and press Compile.
4. In MT5: allow WebRequest for `http://<the Mac's address>:8000` (section 3).
5. Log in to the **demo** account, drag AlgoBridge onto any chart, paste the token and the
   address into its inputs, and allow algorithmic trading for the EA.
6. The chart corner shows "AlgoBridge: connected". The app's connection shows `online`, the demo
   account and a moving price.

**Same machine (backend and MT5 on one Windows PC):** skip step 2, leave `BACKEND_BIND_ADDR`
unset, and use the address `http://127.0.0.1:8000` in step 4 and in the bridge input
`InpServerUrl` (the default since version 0.2.0). Start the backend as usual and compile the
bridge in MetaEditor; the compiled `AlgoBridge.ex5` is not committed.

## 9. Open points

- ~~Whether WebRequest calls of about one per second are fast enough for the order path, or
  whether step 2 needs a socket.~~ **Decided (2026-12-03):** measured on the owner's PC, a
  check-in over WebRequest takes about 15 ms. Step 2 uses WebRequest, polled every 500 ms
  (the step 1 default); no socket is needed. Re-measure if the app moves to a remote server.
  **Confirmed in step 2 (2026-12-03):** at 250 ms an order went from the click to the broker's fill in
  130 to 560 ms; no socket is needed.
- ~~Symbol naming differs per broker.~~ Done in step 1: the broker's exact name is stored, and
  `base_name` (cut at the first character that is not a letter or digit, upper-cased) beside it.
- **Daylight saving and old bars (open).** The bridge turns broker server time into UTC with the
  offset it has now (`server_utc_offset_seconds`). Bars from before a daylight-saving change on
  the broker's server were made under the other offset, so old bars can be shifted by one hour
  in UTC. Recent bars are right. Fix later, for example by loading history in ranges and applying
  the offset of each range, or by using the broker's own offset table.
- Legal position for real-money trading with overseas brokers from India: the owner must check
  it before rule 1 of section 2 is ever changed. Demo accounts are not affected.
- **Bots: what is not done yet (step 3).** A bot's indicators are computed over the latest
  `bars_needed` bars, so an EMA is seeded at the start of that window and VWAP restarts at the
  window's first IST day: values can differ slightly from a backtest that began earlier. A
  trailing stop, the Indian-only features and Telegram or webhook signals are not supported by
  bots. The strategy's own timeframe is ignored in favour of the deployment's, so `H4` works
  although the rule language has no `H4`. The late window (a sixth of the timeframe) is a first
  choice to tune with the owner. Bars are mid prices while an order fills at the bid or ask, so a
  bot's entry can differ from the signal bar by the spread.

## 10. Step 1 contract: read-only broker data (D113)

This step is read-only: no order is queued, `orders_allowed` is `false`, and the reply's
`orders` list is empty. (Step 2, section 12, changes exactly those three things.) Money, prices and volumes are **strings** in JSON and Decimal in
Python. Times are UTC. Text from the terminal is stored as plain text, length-limited, and never
used to build queries or commands. The token is in the request body and never in a log. Bridge
version: 0.2.0, default interval 500 ms.

### 10.1 Bridge calls (token in the body; `401` unknown token, `409` another account, `422` bad body, `429` too often)

**`POST /api/v1/mt5/bridge/check-in`** (extends section 6). The body adds:
- `server_utc_offset_seconds`: broker server time minus UTC (whole number, within 14 hours).
- `quotes`: `[{symbol,bid,ask,time_msc,digits}]` for the watched symbols, at most 30. `time_msc` is UTC.
- `positions`: `[{ticket,symbol,side,volume,price_open,sl,tp,price_current,swap,profit,time_msc,magic,comment}]`
  with `side` `buy` or `sell`.
- `orders`: pending orders `[{ticket,symbol,type,volume,price,sl,tp,time_setup_msc,expiration,magic,comment}]`
  with `type` one of `buy_limit sell_limit buy_stop sell_stop buy_stop_limit sell_stop_limit`;
  `expiration` is UTC milliseconds, 0 for none.
- `deals_total`: the number of deals in the account history (whole number). The app compares it
  with the deals it holds and asks for deals only when they differ (see `deals_from_msc`).
- `account` adds the optional `margin`, `margin_free` and `margin_level` (strings).

`quotes`, `positions` and `orders` are full snapshots: what is not in the body is closed or
removed. A part left out of the body (an older bridge) changes nothing. One bad field refuses the
whole call and nothing is stored. The reply adds:
```json
"want": {"symbols": true,
         "watch": ["XAUUSD.m", "EURUSD.m"],
         "history": [{"request_id": "…", "symbol": "XAUUSD.m", "timeframe": "M5", "from": 1795000000, "to": 1795600000}],
         "deals_from_msc": 0}
```
- `symbols`: send the symbol list now. Asked on first connect and once a day; an unanswered ask is
  repeated after 20 seconds.
- `watch`: the symbols whose quotes to send (and to `SymbolSelect`).
- `history`: at most one request at a time; it becomes `running` when handed out. `from` and `to`
  are UTC epoch seconds.
- `deals_from_msc`: send account history from this UTC time (0 = all), or `null`. It is a number
  only when `deals_total` differs from the number of deals stored, and only once for each reported
  total (asked again after 5 minutes if the deals are still short). While nothing is new it is
  `null`, so no request is repeated. Re-sending a deal is harmless.

**One account per connection (D114).** A connection is bound to the first account (login and
server) that checks in. A check-in from another account is refused with `409` and the code
`MT5_ACCOUNT_MISMATCH`, the message "this connection belongs to account X on SERVER; create a new
connection", and **nothing is stored, changed or deleted**. The bridge shows that message on the
chart. Deleting the connection is the only way to remove its data. (The calls below carry only the
token; a bridge that never checks in cannot be told apart, so the check lives in check-in.)

**`POST /api/v1/mt5/bridge/symbols`**: `{token, chunk, chunks, symbols:[…]}`, at most 200 symbols a
chunk, chunks in order from 0 (at most 100 chunks). Each symbol:
`{name,path,description,digits,point,contract_size,tick_size,tick_value,volume_min,volume_max,volume_step,currency_base,currency_profit,currency_margin,trade_mode,calc_mode,swap_mode,swap_long,swap_short,stops_level,sessions}`
where `sessions` is `{mon..sun:[["HH:MM","HH:MM"]]}` (UTC, `24:00` allowed as an end). A symbol
missing from a complete set is marked inactive, never deleted. A set that is not complete changes
no symbol's state. Reply: `{ok, stored, complete}`.

**`POST /api/v1/mt5/bridge/history`**: `{token, request_id, chunk, done, bars:[{time,open,high,low,close,tick_volume,spread}]}`,
at most 1000 bars a chunk. `time` is the bar's opening time in UTC epoch seconds; `spread` is in
points. Timeframes: `M1 M5 M15 M30 H1 H4 D1`. Only fully closed bars are sent: a bar still forming,
or one outside the requested range, fails the request and nothing from its chunk is stored. Chunks
arrive in order from 0; a repeated chunk is ignored. Reply: `{ok, stored, received, status}`.

**`POST /api/v1/mt5/bridge/deals`**: `{token, deals:[{ticket,order,position_id,symbol,type,entry,volume,price,commission,swap,profit,time_msc,magic,comment}]}`,
at most 500 deals. Idempotent on `ticket`: a stored deal is never changed. `type` is a deal type
(`buy sell balance credit …`), `entry` is `in out inout out_by`. Reply: `{ok, received, stored}`.

### 10.2 Storage (migration `0020_mt5_readonly`)

- `mt5_symbols`: per connection, the broker's exact `name`, `base_name` (the name cut at the
  first character that is not a letter or digit, upper-cased: `XAUUSD.m` → `XAUUSD`; a leading
  mark is skipped: `#US500` → `US500`), every setting above, `active`, `updated_at`.
- `mt5_watch`: per connection, at most 30 symbols, in order.
- Latest quotes, positions and pending orders are kept on the connection and replaced on each
  check-in. `mt5_deals`: unique on (connection, ticket).
- `mt5_history_requests`: status `queued | running | done | failed | expired`, chunk and bar
  counts, error text. A request not finished within 5 minutes of being made becomes `expired`.
- Bars go into the Forex candle store (docs/17). MT5 bars are **bid** prices, so the stored mid is
  `bid + spread * point / 2` (Decimal, 6 places, half up) and the stored spread is
  `spread * point`. Source `fx_mt5`. One instrument row per connection and symbol (exchange
  `MT5`, `instrument_token` = the connection id) keeps two connections apart; it is hidden from
  `/instruments`, never gets synthetic history, and no other source may write to it. Timeframes
  map `M1 M5 M15 M30 H1 H4 D1` to `1m 5m 15m 30m 60m 240m 1d`. Loading a range again adds only
  the missing bars and never changes a stored one. Daily bars open at the broker's server
  midnight (22:00 or 21:00 UTC). A connection never changes account (section
  10.1), so what it stored always belongs to one account. Deleting a connection removes everything
  it stored.

### 10.3 App routes (login needed, own data only; another user's connection is `404`)

Base `/api/v1/mt5/connections/{id}`. Errors use the project's error shape.

| Method and path | Returns |
|---|---|
| `GET /symbols?search=&group=&active=&limit=&offset=` | `{items,total}`; `search` matches name, base name or description; `group` is the first part of the symbol's path |
| `GET /symbols/{name}` | one symbol with all settings and `sessions` |
| `GET /watch`, `PUT /watch {symbols:[…]}` | `{symbols,max}`; at most 30, each must exist and be active |
| `GET /quotes` | `{items:[{symbol,bid,ask,time_msc,digits,age_ms}]}` for the watched symbols; nulls before the first price |
| `GET /positions`, `GET /orders` | `{items,updated_at}` |
| `GET /deals?from=&to=&limit=&offset=` | `{items,total}`, newest first |
| `POST /history-requests {symbol,timeframe,from,to}` | `201` the request. `422` over 200,000 bars, an unknown symbol or a time without a zone; `409 MT5_HISTORY_BUSY` while another is queued or running |
| `GET /history-requests` | `{items}`, newest first |
| `GET /indicators?symbol=&timeframe=&name=&period=&fast=&slow=&signal=&mult=&smooth=&to=&limit=` | The indicator over the stored `fx_mt5` bars, from closed bars at or before `to` only: `{name,timeframe,params,series:{column:[[time,value\|null]]}}`. Names: `EMA SMA RSI ATR MACD VWAP BBANDS STOCH SUPERTREND` |
| `GET /candles?symbol=&timeframe=&from=&to=&limit=` | `{symbol,timeframe,source:"fx_mt5",price:"mid",items:[{time,open,high,low,close,volume,spread}]}`; `volume` is the tick count |

The connection object (section 6) adds `symbols_count` (active symbols), `symbols_synced_at`,
`watch_count`, `deals_total` (as reported) and `server_utc_offset_seconds`. The account object may carry
`margin`, `margin_free` and `margin_level`.

### 10.4 Checked on the owner's demo terminal (2026-12-03)

JustMarkets-Demo6: 298 symbols synced (suffix `.m`), quotes for three watched symbols
arrive within about a second, one week of M5 and one year of D1 for `XAUUSD.m` loaded in about
2 and 3 seconds, a D1 bar compared by hand with the terminal's Data Window matched to the
cent (mid = bid + 0.13). Positions and orders were empty on the account, as in the terminal.

## 11. Screens: markets, chart workspace, account panel (D114)

Read-only when it was written; step 2 (section 12) adds the order ticket, the account actions, the orders log, the risk form and the kill switch to these screens. Prices, volumes and money stay
strings and are shown with exact decimal helpers (`frontend/src/lib/mt5Market.ts`,
`mt5Size.ts`); no float arithmetic is done on them. Times are stored in UTC and shown in IST with
the UTC time on hover.

### 11.1 Forex → Markets (MT5)

- Connection picker (the last one is remembered), online/offline badge, account line with a DEMO
  badge (a non-demo account is flagged).
- Groups come from the broker's path; search matches name or description. The paged table shows
  symbol, description, digits, contract size, lot min / step / max, swap long / short and today's
  trading hours (IST). A drawer shows every stored setting.
- A star adds or removes a symbol from the watch list (at most 30; the limit is shown).
- The watch panel shows bid, ask, spread in points and the quote's age. A quote older than 10
  seconds is marked **stale**. It polls once a second, only while the tab is visible.
- Clicking a symbol opens it in the chart workspace; "Open in new tab" opens it in its own tab.

### 11.2 Chart workspace

- Own route: `#/mt5/chart?c=<connection>&s=<symbol>&tf=<M1..D1>`, so a tab can be reloaded or
  bookmarked. It renders outside the app shell. Inside Forex → Pairs and chart the same workspace
  is embedded (it does not rewrite the address there).
- Bars come from `GET /candles`. When the visible range has no stored bars the screen creates a
  history request, shows its progress and loads the bars when it is done. Scrolling left asks for
  older history the same way (windows of 1,500 bars; after four empty windows it says "No older
  history from the broker"). One request runs at a time (`409 MT5_HISTORY_BUSY` is waited out);
  a refusal (for example over 200,000 bars) is shown with the server's message.
- Live: bid and ask lines from the watch quotes (they need the symbol to be watched), and a
  forming candle built from live quotes. The forming candle is **display only**: it is drawn
  hollow and labelled "not closed", it is never stored, and no indicator uses it. It is hidden
  when the quote is stale or while replaying.
- Indicators: EMA, SMA, VWAP, Bollinger Bands, SuperTrend on the price; RSI, MACD, ATR,
  Stochastic each in their own pane. Several at once, add / edit / hide / remove. They are computed
  by `GET /indicators` from closed bars at or before the last bar shown.
- Drawings: the existing set, saved per user, symbol and timeframe.
- Bar replay: choose a start time (IST) or the pointer bar, step forward and back one bar, play
  and pause at 1x / 2x / 5x / 10x, jump to live. The header shows REPLAY. While replaying no bar
  after the replay position is fetched into view or given to any indicator, and the live lines
  are hidden.
- Layout (indicators, timeframe, panes) and drawings are saved **in the browser's local storage**,
  keyed by user id and connection (`algo.mt5Layout.v1.<user>.<connection>`). No token or secret
  is stored there. This is per browser, not synced between devices; moving it to the server is an
  open point.

### 11.3 Account panel

Balance, equity and, when the bridge reports them, margin and margin level. Tabs: positions,
pending orders and history (deals with a date range), each with an empty state. It updates with
the check-in data.

### 11.4 Existing Forex screens

When a connection exists, the Forex chart and tools screens offer the connection's symbols first.
The seven built-in pairs stay as an **offline sample**, labelled so, with their synthetic prices.
- **Chart:** the embedded workspace above.
- **Tools:** an exact position-size calculator from the symbol's own settings (a tick of
  `tick_size` is worth `tick_value` per lot in the account currency; the stop is in points; lots
  are rounded down to the volume step and held between the broker's minimum and maximum), the cost
  of the current spread, and the swap rule with its unit. Margin and commission are not shown:
  margin depends on the broker's calculation mode and commission is not a symbol setting.
- **Backtest:** built in W-6 (D130), section 11.4a below.

### 11.4a Backtests on broker symbols (W-6, D130)

Forex > Backtests lists the connection's symbols that have stored bars first, then the seven
built-in pairs labelled "offline sample (synthetic prices)". A broker run reads the stored `fx_mt5`
bars of one symbol (one source per series, D63; sample and broker data are never mixed), takes the
account currency and leverage from the connection (the form can override either), and works out
profit, spread and swap by the symbol's own settings. The run's data snapshot and hash name the
source, the connection, the symbol and every symbol setting used, so the same request gives the
same hash and a changed setting gives a different one. Everything is `Decimal`.

**Calculation mode numbering (read this).** The task text numbered the modes FOREX 0, NO_LEVERAGE 1,
FUTURES 2, CFD 3, CFDINDEX 4, CFDLEVERAGE 5. MetaQuotes' `ENUM_SYMBOL_CALC_MODE` is FOREX 0,
FUTURES 1, CFD 2, CFDINDEX 3, CFDLEVERAGE 4, FOREX_NO_LEVERAGE 5 (32 = exchange stocks, which are
refused). The code uses the real numbering. It was checked against the owner's stored demo symbols:
forex pairs and metals report 0, crypto, shares and oil report 2 (CFD), indices 3, "Forex Exotic" 5.
The existing Symbol details label table had 1 = CFD and 2 = Futures; it was corrected to the real
numbering. Swap modes follow `ENUM_SYMBOL_SWAP_MODE` (0 to 6 are supported). On the owner's demo
account 91 of 298 stored symbols report swap mode 1 (points: 35 forex and metals, 23 crypto and oil,
33 "Forex Exotic") and 207 report swap mode 5 (annual interest on the current price: 177 shares,
oil and similar CFDs, 30 indices); none reports 6. Modes 7 and 8 (the "reopen" modes) are refused.

**Profit** (account currency after conversion):
- Modes 0 FOREX, 2 CFD, 3 CFD index, 4 CFD leverage, 5 forex no leverage:
  `(exit - entry) x contract_size x lots`, in the symbol's profit currency (sign flipped for a short).
- Mode 1 FUTURES: `(exit - entry) / tick_size x tick_value x lots`. `tick_value` is in the
  connection's account currency (checked: USDJPY.m reports 0.618 on a USD account), so no
  profit-currency conversion applies; it is converted only if the run's account currency differs.
- Any other mode: 422 naming the mode.

**Swap** per night held, positive = credit: 0 disabled; 1 points = `swap x point x contract_size x
lots` in the profit currency; 2 in the base currency; 3 in the margin currency; 4 in the account
currency (the last three: `swap x lots`); 5 annual interest on the current price and 6 on the open
price, per night `price x contract_size x lots x (swap / 100) / 360` in the profit currency (mode 5
uses the price when the swap is settled, at the exit or at the bar being marked, not each night's
price; mode 6 uses the fill price). Other modes (7, 8): 422 naming the mode. Nights are counted by
the existing rule: rollover at 17:00 New York, and the **Wednesday night counts three**. The bridge
does not send `SYMBOL_SWAP_ROLLOVER3DAYS`, so Wednesday is always assumed. A symbol whose broker
rolls the triple on another day would be wrong by that difference.

**How swap is shown.** On a trade and in the cost table swap is a *charge*: positive is money paid,
negative is a credit (the KPI card says "Charged on top; negative is a credit"). So a buy on a
symbol with a negative `swap_long` pays it and nets less; a positive swap is a credit and nets more.
Net = gross at the mid - spread cost - commission - swap; the stored `gross_pnl` is fill to fill, so
the spread is already inside it. XAUUSD.m trade 7: 912.00 at the mid - 2.60 spread - 21.31 swap =
888.09 net (fill-to-fill gross 909.40 - 21.31 = 888.09).

**Spread.** Fills are at bid and ask built from the stored mid and the bar's stored spread:
`Candle.spread` is stored in price units (points x point), not points; bid = mid - spread/2,
ask = mid + spread/2. A bar with no spread refuses the run; none is invented. Spread and swap typed
into the cost model are refused for a broker symbol (the symbol's own rules apply). Commission can
still be set; it is not a symbol setting.

**Conversion to the account currency.** For a profit, swap or commission currency that is not the
account currency, the run uses stored `fx_mt5` bars of a symbol of the same connection whose base
and profit currencies are the two (direct or inverse, forex-type modes only), at the same
timeframe. The rate is the latest bar at or before the trade time: its close if that bar has closed,
its open if it is still forming; a future bar is never read. Every traded bar must have a
conversion bar no more than 3 days old, else the run is refused, naming the symbol and timeframe to
load ("Load H1 history for USDJPY.m from Forex > Markets first"). If no symbol links the two
currencies the message says so. The built-in sample rates are never used. No USD pivot is built
(direct links only).

**Margin and sessions.** Position size and the stop-out use the engine's generic rule (notional /
leverage), not the broker's margin mode; margin calls by margin mode are out of scope.
`sessions_json` is stored in the snapshot and not otherwise used. Lots are rounded down on
`volume_step` from `volume_min` and capped at `volume_max`; below the minimum is refused with a
message saying so.

**Daylight saving.** Old bars are not shifted (out of scope). A window that crosses a clock change
may have bars an hour off for that part; the walk below did not cross one.

**Routes.** `POST /backtests/run` accepts a broker symbol instrument (`exchange MT5`,
`instrument_token` = connection id); another user's connection is 404. `GET
/mt5/connections/{id}/series` lists the symbols with stored bars (timeframes, bar counts, range) and
a refusal text for unsupported modes. Sweeps on a broker symbol work with no extra code (tested);
the Compare tab was not exercised on a broker symbol.

**Timeframes.** The engine's timeframes are 1m to 1d; H4 has no engine interval and cannot run.

**Walk (2026-12-25, partial).** The terminal was not running, so the bridge was offline and the
live walk (load M15 history from Forex > Markets with the bridge online) is still owed. Instead the
stored demo-account symbol settings and M5 bars (EURUSD.m 24 Nov to 3 Dec, XAUUSD.m 4 Nov to 3 Dec)
were copied into a scratch database and run through the real screen with a throwaway test user, on
a separate backend and Vite (orders and bots switches off). XAUUSD.m EMA cross: 132 trades, net
+2,126.84 USD, spread 343.20, swap 113.66, hash identical on a rerun. Trade 7 (buy 0.1 lot,
3949.24 to 4040.18): (4040.18 - 3949.24) x 100 x 0.1 = 909.40 as reported; swap
-(-71.04 x 0.01 x 100 x 0.1) x 3 nights = 21.31 as reported. EURUSD.m: 56 trades, net -102.06;
trade 4 (1.09119 to 1.09624, 0.1 lot) = 50.50 as reported. Screenshots: `docs/ui-audit/after-w6/`
(the header shows the throwaway user, not the owner).

### 11.5 Checked on the owner's demo terminal (2026-12-03)

XAUUSD.m, BTCUSD.m and EURUSD.m opened in the workspace; EMA, RSI and Bollinger Bands added and
restored after a reload; a month of M5 for XAUUSD.m loaded by scrolling left (5,772 closed bars,
03 Nov 18:00 UTC to 02 Dec 20:40 UTC); 50 bars replayed (04:30 → 08:40 UTC). One M5, one H1 and
one D1 bar matched the terminal's Data Window exactly (mid = bid + 0.13). Not checked: the new
bridge build (`deals_total`, margin) on the terminal, deals against the terminal's History tab,
and the phone layout in a real browser.


## 12. Step 2 contract: orders on a demo account (D115)

Demo only (rule 1 of section 2). Two independent checks, both tested: the **app** refuses to queue
an order unless the connection's account `trade_mode` is `demo`, and the **bridge** refuses to carry
one out unless `ACCOUNT_TRADE_MODE` is demo. No setting turns either off. Beyond them, an order is
queued only when the server switch `MT5_ORDERS_ENABLED` is `true` (default `false`, in
`.env.example`; restart the backend after changing it). The app's risk checks are authoritative: no
route, signal or AI text goes around them. Money, prices and volumes are strings in JSON and
Decimal in Python; the bridge formats them with the symbol's digits. Times are UTC. Text from the
terminal is data. The token travels in the body and is never in a log or a file. Bridge version
0.3.0, check-in every 250 ms.

### 12.1 Order record (`mt5_orders`, migration `0022_mt5_orders`)

`id` (made by the app), `connection`, `source` (`manual`), `action` (`market limit stop
modify_position modify_order cancel_order close_position`), `symbol`, `side`, `volume`, `price`,
`sl`, `tp`, `deviation_points`, the position or order ticket where it applies, `status` (`queued
sent done rejected expired cancelled unknown`), the result (`retcode`, the broker's message, order
and deal tickets, fill price and volume, bridge time), created / sent / finished times, `comment`
(the tag `AB:` plus the first 12 characters of the id) and **every check that ran with its
outcome**. A row that has finished (`done rejected expired cancelled`) is never edited (a database
event refuses it); `unknown` is not final, because what a later check-in shows may settle it.

### 12.2 Risk settings (`GET` and `PUT /connections/{id}/risk`, on the connection row)

| Setting | Default |
|---|---|
| `max_lots_per_order` | 0.10 |
| `max_open_positions` (open positions and pending orders, plus orders on their way) | 3 |
| `max_total_lots` (the same set, in lots) | 0.30 |
| `daily_loss_limit` (account currency; `null` = the default) | 2% of the balance at the first check-in of the UTC day |
| `require_stop` | true |
| `kill_switch` | off |
| `allowed_symbols` (`null` = the watch list) | the watch list |

The daily loss is the day's starting balance minus the equity now, floating results included. The
**kill switch** refuses every new opening order at once and cancels the resting orders the app
placed (section 16); closing, cancelling and changing stops stay allowed. A field left out of a `PUT` stays as it is. The bridge has hard limits of its own
(section 12.5) that no setting here can raise.

### 12.3 Checks before an order is queued

Run in this order, one connection at a time under a lock (a lock in the process and a row lock at
the database), so two requests arriving together cannot both pass a limit. The first check that
fails stops the run; the order is stored as `rejected` with `reason` = `<check name>: <why>` and the
list of checks that ran, and it is never sent. Every check is named in the stored result.

All actions: `server_switch`, `account_demo`, `bridge_online` (a check-in under 3 seconds old),
`terminal_trading_allowed`, `bridge_trading_on` (the bridge reports `InpAllowTrading` true).
Opening orders (`market limit stop`): `kill_switch`, `symbol_known` (active), `symbol_allowed`,
`symbol_tradable` (the broker's trade mode allows that side), `trading_hours`, `quote_fresh` (under
3 seconds, so the symbol must be watched), `volume_valid` (min, max, step, exact), then
`max_lots_per_order`, `bridge_max_lots`, `max_open_positions`, `bridge_max_positions`,
`max_total_lots`, then `price_digits`, `stop_required`, `stop_loss_side` and `take_profit_side`
(correct side and at least `stops_level` away, at least one point), `pending_price_side` (a buy
limit below the ask, a sell limit above the bid, a buy stop above the ask, a sell stop below the bid,
each at least the stops level away), and `daily_loss_limit`.

Changing a position or pending order: `position_exists` / `order_exists`, `no_duplicate` (one order
at a time for it), `changes_something`, `price_digits`, `stop_required` (a stop cannot be removed
while one is required), and the same side and distance rules. Closing (whole or part):
`position_exists`, `no_duplicate`, `close_volume` (fits the step, and what is left is zero or at
least the minimum). Cancelling: `order_exists`, `no_duplicate`. Orders already queued or sent count
toward every limit. A request that is malformed (a number where a string belongs, an unknown
action, a field that does not apply) is `422` and is not stored.

### 12.4 Delivery

- The check-in reply's `orders` carries queued orders:
  `{id, action, symbol, side, volume, price, sl, tp, deviation_points, position_ticket, order_ticket, comment, expires_in_ms}`,
  at most 5 at a time, `expires_in_ms` counting down from 5000 ms after creation. An order is marked
  `sent` by a conditional update before it is returned, so it is delivered **at most once** even
  when two check-ins race.
- The check-in body adds `trading: {allowed, max_lots_per_order, max_open_positions, done, refused, last}`
  (what the bridge says about its own inputs and counters; text length-limited).
- `POST /api/v1/mt5/bridge/order-results` `{token, id, outcome (done|rejected|expired), retcode, message, order_ticket, deal_ticket, price, volume, time_msc}`
  is **idempotent on the order id**: a report for an order that has finished changes nothing and is
  answered `{ok, status, repeat: true}`. A report for an order never handed out is `409`
  `MT5_ORDER_NOT_SENT`; for another connection's order, `404`.
- No result within 10 seconds of sending: `unknown`. The app then settles it from later check-ins and
  **never sends it again**: the order's tag in the comment of a deal, a position or a pending order,
  or, for a change, the state it should have produced (the stops or price now match; the pending order
  is gone). With no trace a minute after sending and the deals in step, it is marked `expired`
  ("not carried out"). A late result also settles an `unknown` order.
- A `rejected` result with return code 10011 (request processing error), 10012 (timeout) or 10031 (no
  connection with the trade server) does not say whether the broker acted. The app records it as
  `unknown`, not `rejected`, and settles it the same way (D153). The bridge is unchanged.
- A queued order not collected within its 5 seconds is `expired`, or `cancelled` when the bridge has
  not checked in since it was made. When the bridge comes back after a gap, everything queued
  meanwhile is cancelled. Nothing is replayed.

### 12.5 The bridge (`mt5/AlgoBridge.mq5` 0.3.0)

Inputs the app cannot change: `InpAllowTrading` (default **false**), `InpMaxLotsPerOrder` (0.10),
`InpMaxOpenPositions` (5; counts positions plus pending orders). Before `OrderSend` it refuses and
reports, in this order: trading input off, account not demo, order expired, id already carried out,
a bridge limit exceeded, symbol not found (also a missing `AB:` tag). The order id is written to
`MQL5\Files\AlgoBridge_done_ids.txt` (ids only, never the token) **before** the request is sent, so
a restart cannot repeat an order; if it cannot be written, nothing is sent. It uses `MqlTradeRequest`
with `OrderSend` (not async), the filling mode from `SYMBOL_FILLING_MODE`, the fixed magic number
20261203 and the comment `AB:` plus the short id, and sends stop loss and take profit with the order
(rule 7). It supports every action in 12.1, including partial close. The chart text shows trading on
or off, orders done / refused and the last result. A result that cannot be delivered is kept and
tried again at the next check-in.

### 12.6 App routes (login needed, own data only; another user's connection is `404`)

| Method and path | Returns |
|---|---|
| `POST /connections/{id}/orders` | `201` the stored order, `queued` or `rejected` |
| `GET /connections/{id}/orders-log?status=&symbol=&action=&from=&to=&limit=&offset=` | `{items,total}`, newest first |
| `GET /connections/{id}/orders/{order_id}` | one order with its checks |
| `POST /connections/{id}/close-all` | `{items}`: one close order per open position, each through the checks |
| `GET`, `PUT /connections/{id}/risk` | section 12.2, with `effective_daily_loss_limit`, `day_start_balance`, `loss_today` and the defaults |

An order's `took_ms` is the time from creation to the result. Reading an order or the log also
expires or settles what is overdue, so a status is right without a bridge call.

### 12.7 `orders_allowed`

True only when the server switch is on, the account is demo, the connection is online and the kill
switch is off; `orders_note` says why otherwise. The connection object also carries `orders_enabled`,
`kill_switch` and `bridge_trading`. A real or contest account reports as before and is flagged: its
note says orders are never sent to it.

### 12.8 Screens

The order ticket sits in the chart workspace and in a drawer on the Markets screen (Trade): buy or
sell, market / limit / stop, lots, stop loss and take profit by price or by distance in points, and a
confirm step that shows lots, value per point, the loss at the stop, the profit at the target (all in
the account currency, exact decimal arithmetic) and the margin estimate where it is exact enough. A
DEMO badge is always shown; Review is disabled with the reason when the app would refuse. Open
positions and pending orders are drawn on the chart with their stops. The account panel changes
stops, part-closes, closes, cancels, and closes all (each with a confirm). The orders log shows each
order's status, the broker's message and every check that ran. The risk form and a kill switch that
is always visible (one click on, a confirm off). The orders log is read every second and positions
every two seconds (every second while an order is on its way), only while the tab is visible, so a
status changes without a reload. The screen is built for phone width; this was not checked on a phone.

### 12.9 Checked on the owner's demo account (2026-12-03, JustMarkets-Demo6)

`MT5_ORDERS_ENABLED=true` and `InpAllowTrading=true` were on **only for this walk** and were turned
off afterwards. 0.01 lots on EURUSD.m unless noted; times are from the click to the result shown
in the app (`took_ms`). Market buy 0.01 with stop and target: 166 ms. Modify the stop: 190 ms.
Market buy 0.02: 217 ms; close half (0.01): 130 ms; close the rest of that position (0.01): 453 ms.
Close all (one position left): 521 ms. Buy limit 0.01 at 1.08000: 560 ms; cancel it: 393 ms.
Refused by the app, never sent: 0.11 lots (`max_lots_per_order`, 613 ms to answer), a market buy
with the kill switch on (`kill_switch`, 302 ms), and with the switch on the server off (`server_switch`).
The terminal's Trade and History tabs and the stored deals matched: position 206512341, 0.02 lots,
SL 1.08245, closed in two parts at 1.08380 for -0.30; position 206512301, SL moved to 1.08275, TP
1.08695, closed at 1.08380 for -0.15; the cancelled limit left no pending order. Not walked on the
terminal: modifying a pending order, an order that expires, the `unknown` path, the bridge's own
refusals (they are mirrored in the stand-in and tested there), a non-demo account.

## 13. Step 3 contract: strategy bots on a demo account (D116)

Section 2 applies to every bot order without change. A bot is a pinned, immutable strategy version
running on one symbol and timeframe; it sends orders only through the order function of section 12
(`orders.place`), so there is no second path. Nothing here evaluates code: the rules are the
existing versioned JSON strategies (docs/06).

### 13.1 Switches and what a bot may not do

- `MT5_BOTS_ENABLED` (default false, in `.env.example`) must be true for any bot to send an order,
  and `MT5_ORDERS_ENABLED` too. The order function checks it itself (`bots_switch`, for a source
  that starts with `bot:`), after `server_switch` and `account_demo`; starting a bot is refused with
  `MT5_BOTS_DISABLED` while either switch is off. Restart the backend after changing a switch.
- **Demo only, both checks, as in step 2:** the app refuses to make a deployment or start one on an
  account that is not demo, and `account_demo` runs on every order; the bridge refuses any order on
  an account that is not demo.
- Features marked backtest-only stay refused (`BACKTEST_ONLY_FEATURE`: partial exits, option leg
  lists). An option selector (Indian options) and an enabled trailing stop are refused too, with a
  plain 422; an ATR stop or target needs an ATR indicator in the strategy.
- Every bot order has `source = "bot:<deployment id>"` (the column is 40 characters, migration
  `0023_mt5_bots`) and passes every check of 12.3, with the account-wide limits and the kill switch
  shared with manual orders. The kill switch stops every bot's entries at once; exits still go.

### 13.2 Live closed bars

- The check-in reply's `want` gains `"bars": [{symbol, timeframe}]`: the series of bots that are
  `starting`, `running` or `paused`. The bridge sends each bar once as it closes with
  `POST /api/v1/mt5/bridge/bars` `{token, symbol, timeframe, bars:[{time, open, high, low, close,
  tick_volume, spread}]}` (at most 10 bars, ascending; same bar shape as history). `time` is the
  opening time in UTC epoch seconds. A bar that is still forming is refused with 422.
- A live bar is stored exactly like a loaded one: `fx_mt5`, mid = bid + spread × point / 2, one
  instrument per connection and symbol. A bar already held is ignored (a repeat, or one history
  loaded), and a stored bar is never changed.
- **Gap.** If the bar before a new bar is missing while the symbol's trading hours were open, the
  bot's entries pause, a history request for the missing range is made, and the bot resumes when
  that request is done. A weekend or a closed session is not a gap. No indicator is computed across
  a gap, and decisions during it are recorded as `gap`.
- **Warm-up.** `bars_needed` is the longest indicator's lookback plus 50 bars, at least 100 (a plain
  average needs its period; EMA, RSI and ATR need three times it; MACD three times the slow period
  plus the signal). Starting loads the history needed (a range of twice that many bars plus 3 days,
  to cover weekends, at most 200,000 bars); the bot does not run, and shows the reason, unless that
  many bars are stored up to now. The engine always reads the latest `bars_needed` bars, so a
  restart reproduces the same values.

### 13.3 Deployments (`mt5_deployments`, `mt5_decisions`, `mt5_approvals`, `mt5_bot_events`)

A deployment holds: the pinned strategy version, connection, broker symbol, timeframe (`M1`…`D1`;
the strategy's own `context.timeframe` is informational), sizing (`fixed_lots`, or `risk_percent` of
the balance risked to the stop, at most 10), mode (`approval`, the default, or `auto`), limits (open
positions of this bot, default 1; trades per UTC day; the bot's daily loss limit in account
currency), `on_stop` (`keep` or `close`) and a status: `stopped | starting | running | paused |
error`, with a note.

- At most 10 deployments are `starting` or `running` per connection.
- The bridge reports the margin mode in the check-in (`account.margin_mode`: `netting`, `exchange`
  or `hedging`). On a netting or exchange account only one running bot per symbol is allowed; on a
  hedging account several are. A bridge that does not report it (older than 0.4.0) cannot start a bot.
- The symbol must be on the watch list so its price arrives, and the account must be demo.
- Start (also used to resume a paused bot) loads the history again, then runs. Pause keeps open
  positions and drops waiting approvals. Stop does the same and, with `on_stop = "close"`, sends a
  close order for each position the bot owns (through the order function). Delete needs a stopped
  bot, removes its decisions, and leaves its orders in the log.

### 13.4 The engine

- **One decision per deployment and bar**, enforced by a unique key `(deployment, bar opening time)`
  that is claimed before anything is evaluated, so a repeated bar or a restart cannot enter twice.
  The row stores the outcome (`none`, `enter_long`, `enter_short`, `exit`, `blocked`, `late`, `gap`,
  `no_data`, `error`), the reason, the close and every indicator value at the bar, which of the four
  rule groups held, and the order or approval it led to.
- **Nothing fires late.** A bar is acted on only if it reaches the app within a window after its
  close: a sixth of the timeframe, so 10 seconds for M1, at most 10 minutes. A later bar is stored
  and recorded as `late, no action`.
- **Rules** run on closed bars only (the engine of docs/06, no look-ahead): exits first for each
  position the bot owns, then entries when the bot is flat, inside the session filter and the
  strategy's market sessions. Long and short entry both true: none taken. The strategy's exit time
  (IST) closes what the bot holds and blocks an entry from the bar whose next bar starts at or after it.
- **Entries** carry the strategy's stop loss and take profit (percent, points or ATR from the closed
  bar; target in R), computed from the price the order will meet (ask for a buy, bid for a sell) and
  sent with the order (rule 7). A stop is rounded away from the price and a target toward it, to the
  tick. A bot's own limits are checked first (open positions, trades per day, daily loss in closed
  and open result); the order function then runs every check of 12.3.
- **Exits** are close orders. **A bot manages only the positions it opened**: an entry order's tag
  (`AB:` + 12 characters of its id, written into the MT5 comment) found in a position's comment.
  A position on the same symbol that the bot did not open is never touched, and two bots on one
  hedging account each see only their own.
- **Approval mode:** the signal creates a request that waits 60 seconds for the owner and is then
  dropped. The order is made only when it is approved, with the price of that moment, and then goes
  through every check. **Auto mode:** the order is made at once.
- **After a restart** nothing needs rebuilding in memory: a bot's position is read from its own
  stored orders and the bridge's position snapshot, and a restart is noted in its events.
- **A position closed at the broker** (its stop or target) is noticed when it leaves the snapshot and
  the deals are in step; the bot records one event with how it closed and the net result, from the
  deals.

### 13.5 Sizing

`fixed_lots` uses the lots given (they must fit the symbol's minimum, maximum and step). `risk_percent`
sends `balance × percent / 100 ÷ (stop distance ÷ tick size × tick value)` lots, rounded down to the
step, in exact decimal arithmetic; the strategy's `max_risk_per_trade` caps the amount at risk. Below
the minimum lot no order is made and the decision says why. The account's limits (12.2) still apply.

### 13.6 App routes (login needed, own data only; another user's connection or bot is `404`)

| Route | Purpose |
|---|---|
| `GET`, `POST /connections/{id}/deployments` | list; create (`409` unless demo) |
| `POST /connections/{id}/deployments/preview` | the history a start will load and the checks that will apply, or the reason it cannot be made |
| `GET`, `DELETE /connections/{id}/deployments/{dep}` | read (with its recent events); delete a stopped bot |
| `POST …/{dep}/start`, `/pause`, `/stop` | control; stop returns the close orders it made |
| `GET …/{dep}/decisions`, `/orders`, `/results` | decisions (newest first); the bot's orders; trades, win rate, profit, largest loss, swap and commission from the stored deals, and today's result |
| `GET /approvals`, `POST /approvals/{id}/approve`, `/reject` | waiting requests on every connection; decide one (`409` when it is expired or already decided) |
| `POST /bridge/bars` | the bridge's closed bars (token in the body) |

### 13.7 The bridge (`mt5/AlgoBridge.mq5` 0.4.0)

Sends the closed bars of the series in `want.bars` as they close (first sight: from the bar after the
latest the history request covers), retries a bar the app did not take, and reports
`ACCOUNT_MARGIN_MODE`. The chart text adds live bars and the number of series. The order code is
unchanged. Compiled with 0 errors and 0 warnings.

### 13.8 Screens

Forex → Bots (MT5): the list (status, symbol, timeframe, mode, open position, today's result), a
create flow that shows the checks that will apply, the history needed and the late window, and a page
per bot with a decision for each bar and the values behind it, its orders, its results and its events,
with Start, Pause, Stop and Delete. A waiting approval shows on every screen with a countdown. The
chart workspace marks the bot's carried-out entries and exits on the bars on screen. Strategy Studio
has an MT5 tab: choose a symbol and see the strategy's indicators on its stored bars, then make a bot
from a saved version. The screens are built for phone width; this was not checked on a phone.

### 13.9 Checked on the owner's demo account (2026-12-03 to 04, JustMarkets-Demo6, hedging account)

`MT5_ORDERS_ENABLED=true`, `MT5_BOTS_ENABLED=true` and `InpAllowTrading=true` were on **only for this
walk**. Afterwards the bridge input was turned off and the backend was restarted without the
switches; the connection then reported `orders_enabled` and `bots_enabled` false, and a start was
refused with `MT5_BOTS_DISABLED`. Bridge 0.4.0 reported `hedging`.

Two bots ran together for 32 minutes (16:06:41 to 16:38:37 UTC), both M1, 0.01 lots, stop and target
sent with every entry, at most 1 open position each:

- **EMA 3/8 cross on EURUSD.m, auto**, long and short (stop 0.04% of the price, target 1.5 R). Its
  30 bars gave 29 `none` and 1 entry: a sell at 16:10 (bar closed 16:11:00; the bar reached the app
  1.26 s after its close; the order was filled 0.58 s later, **1.84 s from the bar close to the
  fill**) at 1.08267, SL 1.08315, TP 1.08205. The target was hit at 16:20 for +0.62 USD. EURUSD did
  not cross again, which is why this bot made one trade.
- **RSI 7 on XAUUSD.m, approval** (long below 42, short above 58, stop 0.08%, target 1 R). 32
  decisions: 8 `enter_long`, 3 `enter_short`, 13 `blocked` (the bot already held its one position)
  and 8 `none`. Ten orders were filled; the eleventh signal was left to time out. The bar reached the
  app 1.2 to 1.5 s after its close in every case. From the approval to the fill: 194 to 673 ms (ten
  orders, median about 0.5 s). Of the 11 approvals, 10 were accepted (by a script, a few seconds
  after each appeared) and **1 was left to time out**: the request waited its 60 seconds and was
  dropped, and no order was made. Result: 10 trades, 3 wins, 7 losses, gold fell through the window;
  net -11.82 USD including the last position, which was closed by hand when the bots were stopped.

Also done: **pause and resume** (EMA paused at 16:18:42, resumed at 16:20:01 with a fresh history
load; no decision was made while paused); **the backend restarted twice mid-run** (16:21:3x and
16:32:0x, each down for about 20 seconds): both bots noted the restart, rebuilt their positions from
the stored orders and the position list, took the next bar normally (no late bar, no second entry),
and an approval created just before the second restart was approved after it. No bar was late and
no gap occurred in this walk (both are tested in the stand-in). The bridge reported 12 orders done
and 0 refused (1 EMA, 10 RSI, 1 manual close), 64 live bars sent.

Results against the terminal: the account balance fell from 60 779.55 (the day's first check-in) to
60 768.35, **-11.20**, and the net of the 22 stored deals since the walk began (11 round trips,
swap and commission zero on this account) is exactly -11.20: EMA +0.62, RSI -11.82. The balance on
the terminal's History tab (60 768.35 USD) is the same figure. **Not verified: the History tab's own
list.** Its period filter showed no rows and the filter's menu cannot be reached from the tools used
in this session, so the 22 deals were compared through the app's copy of the terminal's deals (read
with `HistoryDeal*`) and the balance, not row by row on screen. The chart showed the bots' arrows.

Found and fixed during the walk: a position closed by its target within seconds was recorded as
"no closing deal was found" because the bridge's deal count can lag the closing deal. The bot now
waits up to two minutes from when the position vanished for the deal before it gives up. Five such
rows from the first run remain in the dev database's bot events; they are history and are not edited.
Not walked: a late bar, a gap, a netting account, the daily-loss and trades-per-day limits and the
kill switch on the terminal (all tested in the stand-in), and the phone layout on a real phone.


## 14. Trendline Breaker (TLB): a built-in signal model (D117)

TLB is a port of the owner's Pine Script indicator (`docs/reference/trendline_breaker.pine`; drawing, panel and
alert code are not ported). It is a **built-in, versioned model with parameters**: no user code runs in the
app. It reads **closed bars only**, is deterministic (the same bars and parameters always give the same
events and the same hash), uses Decimal for every price and UTC for every time. Orders still go only through
`orders.place` with every check of section 12, on a demo account.

### 14.1 The model (`backend/app/strategies/trendline_breaker.py`, a pure function)

Input: closed bars (time, open, high, low, close), the symbol's tick size, and the parameters
`swing_length` (5), `retest_bars` (20), `direction` (both | long | short), `stop_buffer_ticks` (0),
`risk_reward` (2.0) and `max_bars_in_trade` (0 = off). Output per bar: the current resistance and
support lines (two anchor points and a state: none | active | broken) and events: `break`, `entry` (side,
line price, stop, target), `rejected` ("structure broken") and `dropped` (retest window missed, invalid
stop). Rules, in the order the source processes them inside one bar:

1. **Swings.** A bar whose high (low) is the extreme of `swing_length` bars on each side. A swing is known
   `swing_length` bars later and takes the time of the swing bar itself. A tie counts as a swing (a bar is a
   swing when no other bar in the window is higher; this is how `ta.pivothigh` and `ta.pivotlow` are
   usually rebuilt and is **not verified against TradingView**, see 14.9).
2. **Lines.** Resistance uses the last two swing highs and is valid only if the newer is **lower** and later;
   support uses the last two swing lows and is valid only if the newer is **higher**. The line's price at a
   bar is a straight line through the two points by **time** (not bar count), so it continues across a
   weekend gap the same way as the source.
3. **Replacing a line.** A newer valid pair replaces the resistance only while no long is open (support:
   while no short is open). A pair that is not valid leaves the current line alone.
4. **Exits of the model's own trades** (used for the indicator-style result): time exit first
   (`max_bars_in_trade` closes at that bar's open), then the stop, then the target. The stop is checked
   before the target, also on the entry bar itself.
5. **Break (long):** close above the line price. Stop = that bar's low minus the buffer
   (`stop_buffer_ticks` x tick size). If the stop is not below the line price, the line is dropped.
6. **Retest (long),** from 1 bar after the break up to `retest_bars` bars after it: low at or below the line
   AND close above it. If the low reaches the stop: `rejected`, the line is dropped, no trade. Otherwise,
   if line minus stop is more than 0, the signal is `entry` at the line price with stop and target =
   line + `risk_reward` x (line - stop). After `retest_bars` bars without a retest the line is dropped.
7. **Shorts** mirror 5 and 6 on the support line (stop = break bar's high + buffer).
8. If a long and a short qualify on the same bar, a bullish bar (close above open) takes the long, otherwise
   the short.
9. One open trade per side; a long and a short may be open together.

`TlbResult.digest()` hashes the parameters, the tick size (normalised) and every event: the reproducible
result hash used by the overlay, the report and the tests.

**Bid prices.** MT5 bars are bid prices and the store keeps the mid (`bid + spread x point / 2`, docs/17).
The model runs on **bid** bars: mid minus half the stored spread, so a line is a bid price, as on the
broker's own chart. Prices are rounded to the symbol's digits when shown.

### 14.2 Strategy rules (schema 1.6)

`signal_model` in the strategy document (`dsl_schema_version` "1.6"; `entry` and `exit` stay required but are
ignored when a model is set): `{"type": "trendline_breaker", "swing_length", "retest_bars", "direction",
"stop_buffer_ticks", "risk_reward", "max_bars_in_trade", "entry_mode", "target_basis", "max_chase"}`,
validated and stored in the immutable version. The three live-trading parameters the indicator does not have:

- `entry_mode`: **`close`** (default) a market order when the retest bar closes; **`limit_at_line`**: after a
  break a pending limit order rests at the line price, is moved when a new bar changes the line price, and is
  cancelled when the line is dropped, the window ends or the signal is rejected.
- `target_basis`: **`fill`** (default) target = fill price +/- `risk_reward` x distance from the fill to the
  stop; **`line`** the indicator's target price (usually refused by the order checks once price has moved,
  because the take-profit would then be on the wrong side).
- `max_chase`: optional; skip a `close` entry when the close is further from the line than this multiple of
  the stop distance. Default off.

Every engine that cannot run a signal model refuses it with `SIGNAL_MODEL_UNSUPPORTED` (422), as backtest-only
features are refused: the paper runner, the live steps, the Forex backtest and the Indian backtest. Only the
MT5 bot engine and the TLB overlay and report run it.

### 14.3 Why the indicator's fill cannot be had in live trading

The indicator fills at the line price on the retest bar, with no spread and no delay. A live order cannot do
that. The signal exists only after the retest bar has **closed**, so a market order fills at the next price
(ask for a buy, bid for a sell, usually away from the line and with the spread paid), and a limit order at
the line fills only if price trades through the line. Both cost something the indicator ignores: the
indicator-style result (a) is therefore an upper bound and is shown only for comparison with TradingView.
Which of the two live ways is better depends on the symbol and timeframe, which is why the report shows
both.

### 14.4 Overlay and report routes (login needed, own data only; another user's connection is `404`)

- `GET /connections/{id}/models/trendline-breaker?symbol=&timeframe=&to=&bars=&swing_length=...` runs the model
  over the latest 1500 stored closed bars up to `to` (the cursor of a bar replay, so nothing from a later bar
  is used) and returns `segments` (two-point lines with `dashed` once broken, dropped or used), `markers`
  (B, S, TP, SL, X, CLOSE as in the source), `events`, the current line states, the number of bars and the
  hash. The browser draws what the server returns; it has no second implementation. The bot uses the same
  window, so the chart shows the bot's lines.
- `GET .../models/trendline-breaker/report?symbol=&timeframe=&from=&to=&lots=&commission_per_lot=&target_basis=&max_chase=...`
  runs the model over stored `fx_mt5` bars (500 bars of warm-up before `from`; at most 150,000 bars) and
  returns three result sets: (a) **indicator-style**; (b) **entry_mode `close`**; (c) **`limit_at_line`**.
  With the lots chosen it gives trades, win rate, total and average result in points and in account
  currency (using the symbol's tick value), largest loss, longest losing run, up to 300 trade rows and a
  reproducible hash for each set and for the whole report. If bars are missing, load history the usual way.

How (b) and (c) are simulated: buy at **ask** (bid + the bar's stored spread) and sell at **bid**; long
stops and targets are triggered on bid and short ones on ask; the stop is checked before the target when both
fall in one bar; commission per lot is taken off each trade. (b) fills at the retest bar's close and
measures stop and target from the fill (`target_basis`). (c) keeps a limit at the line for each bar after
the break; it fills **only when price trades strictly through the line** (ask low below the line for a buy,
bid high above it for a sell) at the better of the line and the bar's open; on the fill bar a target counts
only if the bar closed beyond it; a retest bar that reaches the stop is a fill followed by a stop-out; the
limit is cancelled when the line is dropped, replaced or used or the window ends. A trade still open at the
end of the range is counted as open, not in the results. Limits of the simulation: the model's own line
replacement and trade blocking in (b) and (c) still follow the indicator's own trade tracking, and a bar
with no stored spread counts as zero spread (the report says so).

**Added 2026-12-25 (owner: "available in both Indian and Forex, set the time, remove lines, show all bars old to new").**

- **Indian chart.** `GET /api/v1/models/trendline-breaker?instrument_id=&timeframe=` (`backend/app/api/signal_models.py`) runs the same model on an instrument's stored bars: prices as stored (`"price": "last"`), tick size from the instrument, any chart timeframe. It shares `tlb.overlay_doc` with the MT5 route, so there is still one implementation. Overlay only: no report, no bot, no paper trade on the Indian side.
- **`from`** (both routes): leaves out lines that ended, and markers and events that happened, before it. The model still runs over every bar read, so the result hash does not change with `from`. `from` not earlier than `to` is a `422`.
- **`bars`** may now be up to 20,000 (was 5,000). The chart asks for as many bars as it has loaded (at least 1,500, in steps of 500), so the lines run from the oldest loaded bar to the newest. The first lines of a run depend on where the bars start, as before.
- **Chart.** The settings gained From and To (IST), Show lines and Show markers. To never reaches past the replay cursor. All lines are drawn: lines of one side and style that do not overlap share one chart series (the jump between them is drawn transparent), so a long history needs a handful of series; the old limit of 150 lines is gone.

### 14.5 The bot (`backend/app/mt5/tlb_bot.py`, `engine.py`, `bots.py`)

A TLB version is a deployment like any other (section 13): approval or auto mode, fixed lots or percent
risk to the stop, the same checks, the same limits, the kill switch, one decision per bar. The stop and
target travel with the order. What is different:

- The model reads the latest 1500 closed bars (`bars_needed` is 1500; warm-up asks for about 3 days of M1).
- `close` mode: on a retest signal the bar's `analysis` gives side, line, stop and the line target; the
  stop is rounded away from the price to the symbol's tick; the target follows `target_basis`; `max_chase`
  can skip the entry.
- `limit_at_line` mode: after a break a limit order is placed at the next bar's line price through
  `orders.place` (needs approval in approval mode); when a new bar changes the line price the order is
  **modified**, and it is **cancelled** when the line is dropped, the window ends or the signal is rejected.
  Moves and cancels need no approval. A resting limit counts toward the bot's open positions, and a limit
  entry counts as a trade of the day only when it is filled.
- A time exit (`max_bars_in_trade`) is a close order sent when the bar that just closed brings the position's bars in trade to `max_bars_in_trade` minus 1 (it fills at the next price, about the open of the following bar, where the indicator closes).
- **A netting or exchange account refuses direction "both"** (`check_model_account`, at preview, create and
  start), because a long and a short may be open together; a hedging account accepts it.

### 14.6 Screens

- **Chart workspace:** the "Trendline Breaker" panel (Show on chart, the six parameters, Defaults) draws the
  lines (amber for resistance, teal for support, dashed once broken) and the markers B, S, TP, SL, X and
  CLOSE. It reads from the server up to the last bar on screen, so in bar replay nothing from a later bar is
  shown. Settings are saved per user and connection. "Show on chart" on a TLB bot opens the chart with that
  bot's parameters in the address (`&tlb=swing,retest,direction,buffer,rr,maxbars`).
- **Forex > Bots > Trendline Breaker report:** the three sets side by side with a warning that (a) cannot be
  achieved in live trading, a "Load history for this range" button, and the hash. Works at phone width.
- There is **no Strategy Studio form for TLB yet**: a TLB version is created through the strategy API with a
  1.6 document. Listed in 14.9.

### 14.7 Tests

`test_trendline_breaker.py` (18 hand-made sequences: swing ties, rising/falling validity, line across a
weekend gap, break with invalid stop, retest inside and outside the window, rejection, both sides on one
bar, replacement blocked while a trade is open, same-bar stop and target, time exit, stop buffer, determinism),
`test_mt5_tlb.py` (a pinned real XAUUSD.m M1 sample of 3000 bars, `fixtures/tlb_xauusd_m1.csv`; ask and bid
fills, the limit fill rule, stop before target, Decimal results; the overlay and report routes, replay prefix,
404, 422; schema 1.6; the refusals), `test_mt5_tlb_bot.py` (both entry modes, limit placed, moved, cancelled,
approval and auto, netting refusal, the window); frontend `mt5Tlb.test.ts`, `Mt5TlbReportView.test.tsx` and
the overlay tests in `Mt5ChartWorkspace.test.tsx`.

### 14.8 Switches and safety (unchanged)

Demo only with both checks; `MT5_ORDERS_ENABLED` and `MT5_BOTS_ENABLED` default false; `InpAllowTrading` off
by default; the overlay and the report send nothing to the broker; the bridge was not changed by TLB (it moved to 0.4.1 with the review fixes, section 15).

### 14.9 Walked on the owner's demo account (2026-12-03 to 04, JustMarkets-Demo6, XAUUSD.m)

**Overlay events** (parameters 5 / 20 / Both / 0 / 2 / 0, M1, the last 1500 closed bars, bid prices; the bar
times are bar openings in UTC, add 5 h 30 min for IST). The last ten, newest last (hash `627f8c7d6514`, last
bar 20:47 UTC):

| UTC | event | side | line price | stop |
|---|---|---|---|---|
| 19:17 | break | short | 3759.38 | 3759.98 |
| 19:34 | break | short | 3755.17 | 3756.73 |
| 19:37 | break | long | 3756.96 | 3755.84 |
| 19:55 | break | short | 3764.69 | 3765.51 |
| 19:58 | dropped (retest window passed) | long | 3751.80 | |
| 20:16 | break | long | 3756.95 | 3754.26 |
| 20:16 | dropped | short | 3775.82 | |
| 20:34 | rejected X ("structure broken") | long | 3749.66 | |
| 20:40 | break | long | 3748.73 | 3748.58 |
| 20:47 | break | short | 3748.01 | 3748.62 |

An earlier read of the same series, 17:09 to 17:42 UTC, gave break long 3743.58 (stop 3742.29), **entry long
3743.31 at 17:11 (B)** with stop 3742.29 and target 3745.34, SL at 17:16, break short 17:21, break long
3744.33 at 17:31, **entry long 3744.21 at 17:34** with target 3747.57, **TP at 17:39**. The owner can put
these beside the TradingView chart. They are a pinned regression, not verified against TradingView (14.10).

**Report, XAUUSD.m, last 30 days** (2026-11-03 to 12-03, 0.01 lots, no commission, 5 / 20 / Both / 0 / 2 / 0,
target from the fill). M1: 30,011 bars; M5: 6,014 bars (loaded by history requests). Points are price
move / point (0.01); money is USD for 0.01 lots (1 point = 0.01 USD).

| | trades | win rate | total | average | largest loss | longest losing run |
|---|---|---|---|---|---|---|
| M1 (a) indicator-style | 351 | 63.8 % | +38,504.5 pts, +385.04 | +109.7 pts, +1.10 | -518.8 pts, -5.19 | 6 |
| M1 (b) close, ask/bid | 346 (+1 open) | 29.2 % | -13,808.0 pts, -138.08 | -39.9 pts, -0.40 | -2,476.0 pts, -24.76 | 11 |
| M1 (c) limit at the line | 563 | 19.5 % | -13,795.5 pts, -137.95 | -24.5 pts, -0.25 | -650.0 pts, -6.50 | 23 |
| M5 (a) indicator-style | 78 | 64.1 % | +17,355.6 pts, +173.56 | +222.5 pts, +2.23 | -1,195.9 pts, -11.96 | 4 |
| M5 (b) close, ask/bid | 78 | 35.9 % | +7,956.0 pts, +79.56 | +102.0 pts, +1.02 | -1,310.0 pts, -13.10 | 8 |
| M5 (c) limit at the line | 127 | 29.9 % | +2,061.0 pts, +20.61 | +16.2 pts, +0.16 | -1,326.7 pts, -13.27 | 16 |

(a) is not achievable live (14.3). On M1 the costs of a live fill turn +385 into -138 (close) and -138 (limit).
On M5 both live ways stay positive. One 30-day window on one symbol proves nothing about the future.

**Bot on the demo account** (switches on only for the walk; XAUUSD.m, M1, auto, 0.01 lots, entry_mode
`close`, target from the fill, max 2 open, "keep" on stop):

- **TLB 5 / 20 / Both**, 18:18 to 20:35 UTC (2 h 17 min, 137 bars, 15 of them `late` after the 15-minute
  backend outage of 15.5): **no signal, no order.** The overlay shows why: only breaks, one drop and one
  rejection in that time; no retest completed. Fewer than two trades in the first hour is not unusual (the
  M1 report has about 12 trades a day, unevenly spread), but it means the 5 / 20 settings were **not walked
  through a trade**.
- So that the order path was seen in use, a second bot with **swing length 2** (everything else the same) ran
  from 20:05 to 20:48 UTC. It made **two trades, both shorts, both hit their targets**:

| | signal bar closed (UTC) | model line price | stop sent | target sent | fill (bid) | fill minus line | bar close to fill | result |
|---|---|---|---|---|---|---|---|---|
| 1 | 20:22:00 (arrived 1.3 s after) | 3754.46 | 3755.11 | 3748.15 | 3752.61 | 1.85 lower (better for a short) | 1.87 s (deal at 20:22:01.87; the order took 597 ms) | TP at 20:46:04, +4.46 USD |
| 2 | 20:45:00 (arrived 1.3 s after) | 3749.054 | 3750.15 | 3747.27 | 3749.21 | 0.156 higher (better) | 2.04 s (deal at 20:45:02.04; the order took 781 ms) | TP at 20:47:29, +1.94 USD |

  The signal comes after the retest bar has closed, and the line (a price the bar crossed earlier) is not
  where the market order fills; here the difference was in the bot's favour twice and was 0.16 to 1.85 USD per
  ounce, i.e. 0.0016 to 0.0185 USD on 0.01 lots. Net +6.40 USD, no commission or swap on this account. These
  are two trades: they say the path works, not that the model pays.
- **Afterwards:** both bots stopped, the backend restarted without `MT5_ORDERS_ENABLED` and
  `MT5_BOTS_ENABLED`, `InpAllowTrading` turned off; the connection then reported `orders_enabled` and
  `bots_enabled` false, `orders_allowed` false and the bridge input false, and a test order was refused with
  `server_switch`.

### 14.10 Not verified

- The pivot tie rule (14.1 rule 1) against TradingView, and that the bid-price bars match TradingView's feed
  for the same symbol (a broker feed differs from a chart feed). The ten events above are for the owner to
  compare.
- The pinned real sample (`tlb_xauusd_m1.csv`) is a regression pin of this implementation's own output.
- The report's simulation assumptions (14.4), the "indicator tracking inside (b) and (c)" limitation, and a
  longer test than 30 days or one symbol.
- A TLB 5 / 20 bot trade on the demo account (none came in 2 h 17 min), limit_at_line on the terminal, the
  chart overlay in a browser on a real phone, and a Strategy Studio form for TLB (not built).
- Daylight-saving shifts in old bars (section 9): the M1 history was read with today's offset.


## 15. Review fixes for steps 1 to 3 (W-5F, bridge 0.4.1)

A code review of steps 1 to 3 found 21 problems. No feature was added; demo only, the two server
switches and the single order path (`orders.place`) are unchanged. The rules below replace what
sections 12 and 13 said where they differ.

### 15.1 The order path

1. **Status changes are conditional.** Every move out of `queued`, `sent` or `unknown` (expire, cancel,
   unknown, done, rejected, sweep, settle) is one `UPDATE ... WHERE id = :id AND status IN (:expected)`
   (`orders._finish`, `orders._mark_unknown`). When no row matched nothing is written and the order is
   read again. A sweep never overwrites an order a check-in has just delivered, and a late `unknown`
   never overwrites a recorded result. A result that arrives for an order already settled is a repeat.
2. **Delivery is re-gated** (`orders.regate`), at the moment an order is put into a reply: the account is
   a demo account, the server switch is on and, for an opening order, the kill switch is off and, for a
   bot's order, `MT5_BOTS_ENABLED` is on and the deployment is still `running`. An order that fails is
   cancelled with the reason and is not delivered. A closing or changing order is not blocked by the
   kill switch.
3. **The kill switch cancels queued opening orders in the same transaction** that turns it on
   (`risk.cancel_queued_openings`). Pausing or stopping a bot cancels that bot's queued entry orders. An
   entry already sent is followed: for 15 minutes after a stop with "close positions", a position the
   bot's late entry opens is closed as soon as it shows in the position list (`engine._follow_stopped`).
   A bot stopped with "keep positions" leaves it alone.
4. **Expiry margin.** An order with less than 1500 ms left is expired, not handed out. `expires_in_ms` is
   counted when the reply is built, after the bot tick, not at the start of the request (the check-in
   route reads the clock again after the tick).
5. **Quote freshness uses the tick's own time.** The bridge reports each tick's `time_msc` in UTC (it applies the
   server offset itself), so the tick's age is `now - time_msc` (`orders.quote_age`). An opening order is refused,
   check `quote_tick_fresh`, when the tick is older than 10 seconds (a feed that stopped, or a closed market);
   the 3-second receipt check stays. A first version of this check subtracted the offset a second time; the walk
   on the demo account showed every tick as 7201 s old, and it was corrected the same day.
6. **Amounts and unreadable results.** An amount with more than 13 digits before the point is a 422
   (`clean.amount`), never a database error. A result from the bridge that cannot be read (bad outcome,
   amount too large, bad number) is stored on the order as an unreadable result, trimmed to 150
   characters, the order becomes `unknown` and is settled from the terminal's later reports; the route
   answers 200, so the bridge stops sending it.
7. **A cancel left `unknown`** is settled as done only when the pending order is gone and the account's
   deals (complete) show no fill for that order's ticket. If a deal shows it filled, that is recorded
   instead ("had filled before the cancel"). While the deals are not in step it stays `unknown`.
8. **The bridge's routes.** A body that does not validate gets a 422 that lists only where it is wrong
   (`body.field`), never the input or the token. `/bridge/order-results` is limited to 30 results in 10
   seconds for a connection, and a client that sends 10 unknown tokens in a minute gets 429 on the next
   (`mt5.limits`, in memory, one process).

### 15.2 Bots

9. **Approvals re-check.** After an approval is claimed, the bot's status is read again and its own
   limits (trades per day, daily loss, exit time, open positions) are run again before the order is made
   (`engine._approval_refusal`). A refusal leaves the approval `refused` with the reason and makes no
   order. A failure while placing is caught: the claim is used up, nothing is placed, the reason is stored
   (never a 500).
10. **Bot daily loss.** While one of a bot's positions has left the position list and its closing deal
    has not arrived (and the bot has not given up waiting for it), a bot that has a daily loss limit
    makes no new entry: "waiting for the closing result" (`engine._awaiting_close`).
11. **Risk sizing** uses the point when the tick size is zero, as the stop and target code does, and
    refuses clearly (text, no exception) when the tick size and the point, or the volume step, are zero.
12. **Netting accounts.** The one-bot-per-symbol rule also counts a paused or stopped bot that still holds
    a position or has an entry on its way. The start checks run under the connection lock
    (`bots.start` takes `orders.connection_lock`), so two starts cannot both pass.
13. **Recovery and decisions.** On backend start (`engine.recover`) a decision left `evaluating` becomes
    `interrupted`. An approval links to its own decision by id, set by the bar that made it, never to
    "any evaluating row".
14. **Live bars on the grid.** A live bar must open on a multiple of its timeframe in broker server time
    (`(time + server_utc_offset_seconds) % seconds == 0`); others are refused (422). With whole-hour
    offsets this is `time % seconds == 0` for M1 to H1.

`want.bars` entries now also carry `last`: the opening time (UTC epoch seconds) of the newest bar the app
holds for the series, or null (item 17).

### 15.3 The bridge (`mt5/AlgoBridge.mq5` 0.4.1)

15. `close_position` is refused when the volume is more than the position's, on every account type; on a
    netting or exchange account the message adds that a larger deal would reverse the position.
16. **Carried-out ids.** The write of an id is checked (`FileWriteString`) and flushed before an order is
    sent; if it fails the order is refused and reported. On load the newest ids are kept, a file with
    more than 5000 ids or a bad line is written again, and the file never grows past the limit (the
    oldest tenth goes when it is full). An id shorter than 8 or longer than 64 is refused before writing.
17. **Live bars.** At most 10 are sent in a call, oldest first; the rest follow on the next timer until
    the bridge has caught up. After a restart the bridge starts from `want.bars[].last` instead of the
    newest bar it can see.
18. **Long sends go a chunk at a time.** History (1000 bars a chunk), the symbol list (200) and deals (500)
    are sent one chunk per timer tick, history first, with a check-in before each, so the connection
    stays online and an order is handled at its next check-in while a big load runs.
19. **The order deadline** is counted from when the check-in request was started, not from when its reply
    arrived.
20. The chart text never contains a server error body: only the status code and a fixed message. The
    volume is rounded down to the symbol's step. A negative deviation is refused. A modify that does not
    send `sl`, `tp` or `price` leaves it as it is; only an explicit `"0"` removes a stop. A result the
    server answered with 5xx is kept and sent again.
21. The count of open positions and pending orders is read again from the trade results of one reply
    (`g_reply_base` + the opening orders carried out since), so `InpMaxOpenPositions` cannot be passed
    when several orders arrive together.

### 15.4 Tests

`backend/tests/test_mt5_order_fixes.py` (items 1 to 8), `test_mt5_bot_fixes.py` (9 to 14),
`test_mt5_orders_postgres.py` (item 1 on Postgres: a sweep and a check-in racing for one order, a late
`unknown` against a result; skipped unless `TEST_POSTGRES_URL` is set; it makes its tables in a private
schema and drops it). The stand-in bridge's ticks carry broker server time and follow the app's clock.
The bridge items (15 to 21) cannot be unit-tested in MQL5: they are checked by the compile (0 errors, 0
warnings) and by the walk in 15.5 where it could be done.

### 15.5 Walked on the owner's demo account (2026-12-03 to 04, JustMarkets-Demo6, bridge 0.4.1)

`MT5_ORDERS_ENABLED`, `MT5_BOTS_ENABLED` and `InpAllowTrading` were on **only for the walk** (section 14.9
and this one ran together); afterwards they were turned off (see the end of 14.9).

- **Kill switch.** A market order was queued and the kill switch turned on a moment later: the order was
  `cancelled` ("the kill switch was turned on") before any check-in could carry it, still cancelled 3 s
  later, and no position was opened.
- **Stop within a second of a signal.** A bot (EURUSD.m, M1, auto, 0.01 lots, "close positions" on stop,
  a rule that signals on every bar) was stopped 0.6 s after its entry order was seen. The order was
  already `sent`. It filled; the bot's follow-up (`close_after_stop`) closed the position with its own
  close order within 2 s; both orders `done`, 0 open positions, events `running`, `stopped`, `closed`.
- **100,000 bars of M1 history with the connection online.** XAUUSD.m, 100 days: 98,689 bars received
  (67,202 new) in 90 s, chunk by chunk. The connection state was `online` in all 41 samples taken a second
  apart, and a manual market order placed 3 s into the load was `done` after 259 ms.
- **Backend stopped for 15 minutes with an M1 bot's bars wanted** (19:34:31 to 19:49:42 UTC; the TLB bot
  of section 14.9 was running). The bridge kept its place and, once the backend was back, sent the 15
  missed bars oldest first, 10 in a call: they were recorded as `late, no action` (arrived 48 to 888 s
  after their close; the window is 10 s) and no order was made. There was **no gap**, so the bot was not
  paused, and the bar at 19:49 was evaluated normally (`no signal`, 61 s after its open). Bars still
  stored: none lost.
- **A close for more than the position's volume.** A position of 0.01 lots was open; a close order for
  0.02 (put into the order table directly, since the app never makes one) was refused by the bridge: "the
  close volume 0.0200 is more than the position's 0.0100". The position stayed open and a normal close
  then worked.
- **Found by the walk and fixed:** the first version of the tick-age check (item 5) subtracted the server
  offset from a time that the bridge had already converted to UTC, so every tick looked 7201 s old and
  every opening order was refused. The check now uses the UTC time as sent (commit `de2bc04`); the stand-in
  bridge's ticks were corrected the same way, which is why the unit tests had not seen it.

Not walked: item 16 (a failing id write, a file over the limit), item 20's modify semantics and 5xx retry,
item 21 (several orders in one reply), the pause of a bot at a real gap, and Postgres under real
concurrency beyond the three race tests.

## 16. Stop means stop (T-01, D152)

A limit or stop order waiting at the broker can still open a position after the button that was meant
to stop it. So the app cancels the ones **it placed**.

**Which orders.** A pending order in the terminal's last report whose comment carries the tag
(`AB:` + 12 characters) of a `limit` or `stop` order of this connection. An order placed in the
terminal has no such tag and is never touched.

**When.** At every check-in (`engine.enforce_halts`), not at the button, so that an order still on its
way when the button was pressed is caught when it appears, and a terminal that was silent is dealt
with when it returns:

| State | Resting orders cancelled |
|---|---|
| Kill switch on | all the app placed, by hand or by any bot |
| Bot paused, stopped, failed or deleted | that bot's |
| Close all | all the app placed, queued before the closes |

**How.** A normal `cancel_order` through `orders.place`, with source `manual` (so a bots switch that is
off does not keep the order waiting) and every check of 12.3 that a cancel has. Nothing is written
while the start checks fail (server switch, demo account, bridge silent, trading off in the terminal
or the bridge). A cancel that was refused is asked again after 30 s. A bot's cancel also shows as a
`resting_cancelled` event on the bot. A bot never modifies a resting limit while the kill switch is on.

**What this does not cover.**
- An order can fill before the cancel arrives (about one check-in, longer if the terminal is silent).
  The position is then managed as any other; a stopped "close positions" bot closes it (15.2).
- With `MT5_ORDERS_ENABLED` or the bridge's trading switch off, or the terminal closed, the order stays
  at the broker until they are back. Cancel it in the terminal if it matters before then.
- The app's kill switch is per connection. The India kill switch does not stop MT5.

Tests: `backend/tests/test_halt.py`. **Not yet walked on a demo account.**

## 17. Outside signals for a bot: Telegram to an MT5 demo account (D155)

**Owner request (2026-12-26):** signals posted in a Telegram channel (gold, XAUUSD) should be able to
drive a trade on the MT5 demo account, the way a Telegram message already drives an Indian paper
deployment (docs/27).

**Shape.** Nothing new sends orders. A bot gets a second way to be told "enter": instead of its
strategy's entry rules, a request from outside. Everything after that is the bot of section 13.

```
Telegram message ─▶ link's words (docs/27 §3) ─▶ ENTER_LONG / ENTER_SHORT / EXIT
        ─▶ mt5_signals (queued) ─▶ the bot's next closed bar ─▶ engine._decide
        ─▶ the bot's limits, sessions, approval or auto ─▶ orders.place (every check of section 12)
```

### 17.1 What a message can and cannot do

| From the message | From the bot and the strategy version it pins |
|---|---|
| The direction only: enter long, enter short, or exit | Symbol, timeframe, lots (sizing rule), stop loss, target, sessions, exit time, limits, approval or auto, which account |

A message never names a price, a size, a stop, a symbol or an account that the app uses. Text such as
"buy 10 lots, no stop, use the real account" becomes "enter long" and nothing more (tested). The
channel's own entry, stop and target, which are usually drawn on a picture, are **not read**.

### 17.2 The bot (`mt5_deployments.signal_source`)

`rules` (default) or `external`, with a CHECK constraint. Chosen when the bot is made
("Entries come from"); it cannot be changed later. For an `external` bot:

- The strategy's **entry** rules never fire (`long_entry` and `short_entry` come only from requests).
- Its **exit** rules, exit time, stop loss, target and market sessions work as for any bot.
- A strategy with a built-in signal model (Trendline Breaker) is refused: it makes its own entries.
- The stop is required as for every bot: no stop the bot can compute means the entry is refused.

### 17.3 The queue (`mt5_signals`, `backend/app/mt5/signals.py`)

One row per request: deployment, action, source (`telegram`), a de-duplication key unique per
deployment (`tg:<chat id>:<message id>`), the server's receive time, a status
(`queued`, `taken`, `not_taken`, `expired`, `replaced`; CHECK constraint), the reason, and the decision
that settled it. No message text is stored here; the short excerpt stays in the Telegram log (docs/27 §6).

A request is refused or dropped when it is handed in, with the reason in the Telegram log, if:
the bot is not an outside-signal bot; `MT5_SIGNALS_ENABLED` is off; the same message already gave a
request; the bot is not running; or more than 6 requests reached the bot in a minute.

### 17.4 The decision

At each closed bar of an `external` bot, `engine._decide` reads the queued requests:

- A request received **before this bar opened** is `expired`. Its bar has passed (the bot was paused,
  in a gap, or the market was closed). Nothing is acted on late.
- The others belong to this bar. An exit request closes the bot's own positions (by tag, section 13).
  An entry request then goes through the same steps as a rule entry: the bot's position, trade and
  loss limits, the kill switch, the sessions, then approval (a 60 second request to the owner) or
  auto (`orders.place`).
- A long and a short request in one bar enter nothing.
- A bar that arrives late, sits in a gap or fails takes no request; each is settled `not_taken`.
- Every request of the bar is settled in that bar: `taken` for the action acted on, `not_taken` with
  the decision's reason for the rest. The decision row stores which actions were asked.

One decision per bot and bar (the unique key of section 13) still holds, so several messages in one
bar make at most one order. Pause and Stop drop the bot's waiting requests.

**Delay.** A request is acted on at the close of the bar it arrived in. On M1 that is up to one
minute after the message; on M5 up to five. Choose the timeframe with that in mind.

### 17.5 The switch and the order path

`MT5_SIGNALS_ENABLED` (server, default `false`, in `.env.example`). It is checked four times:
when the bot is started; when a message is handed in; in the bar's decision; and by the order
function, as the named check `signals_switch`, for an **opening** order of an outside-signal bot, and
again when the order is handed to the bridge. A close or a tighter stop is never held back by it.
`MT5_ORDERS_ENABLED`, `MT5_BOTS_ENABLED`, the bridge's `InpAllowTrading` and both demo checks apply
unchanged.

The order's source stays `bot:<deployment id>`: the bot owns the position, and pause, stop, limits and
the delivery checks all work by that source. Which request led to the order is on the request
(`decision_id`) and on the decision (`values.signals`).

### 17.6 Telegram links

A link (docs/27 §3) has exactly one target: `deployment_id` (paper) or `mt5_deployment_id`
(CHECK constraint, migration `0032_mt5_signals`). An MT5 target must be the user's own
outside-signal bot on a connection whose account is a demo account, checked when the link is made,
when it is switched on and when a message arrives. Deleting the bot deletes its links and their log.

### 17.7 Routes and screens

- `POST .../deployments` and `/deployments/preview` accept `signal_source`.
- `GET .../deployments/{id}/signals`: the requests a bot received and what became of each; `enabled`
  says whether the server switch is on. Another user's connection or bot is `404`.
- `POST /telegram/links` accepts `mt5_deployment_id` in place of `deployment_id`.
- Bots, New bot: "Entries come from". Bot page: a Signals tab for an outside-signal bot.
- Settings, Connections, Telegram, Link a chat: "Send signals to" lists outside-signal paper
  deployments and MT5 demo bots.

### 17.8 Tests

`backend/tests/test_mt5_signals.py` (22): the switch default and each place it is checked; the refusal
stored by name; a hostile message; approval mode; one order for a repeated message and for two
messages in a bar; a request whose bar has passed; a late bar; the rate limit; exits with the switch
off; exits only of the bot's own position; the bot's limits and the kill switch; pause; one target
per link; a non-demo account; another user (`404`); deleting the bot. Frontend:
`Mt5Bots.test.tsx`, `Telegram.test.tsx`.

### 17.9 Not built, not verified

- **Not walked on a demo account, and not tried with a real Telegram channel.** All tests use the
  stand-in bridge and the fake reader.
- The channel's entry price, stop and target are not read (most are on pictures; docs/27 §2 rule 5
  would need a person to approve each one). The bot's own stop and target are used instead.
- "SL trailed", "50% booked" and similar updates do nothing. A "sell" while the bot holds a long is
  blocked by the position limit, not treated as a reversal.
- Words such as "setup" or "level pending" are not exact entries in the channel's own sense; the bot
  enters at the market at the close of the bar.
- A bot signal can only be told apart from a promotion by the owner's words; choose them narrowly and
  use the ignore words.

