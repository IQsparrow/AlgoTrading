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
- **Backtest: not built for broker symbols.** The engine needs (1) an `FxPair` record per broker
  symbol filled from the stored settings, (2) profit and swap by the symbol's calculation mode
  instead of the built-in pair rules, and (3) conversion rates to the account currency taken from
  stored broker bars instead of the built-in sample rates. That is more than a small change, so the
  screen says so and keeps the built-in pairs as an offline sample.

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
**kill switch** refuses every new opening order at once; closing, cancelling and changing stops
stay allowed. A field left out of a `PUT` stays as it is. The bridge has hard limits of its own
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
