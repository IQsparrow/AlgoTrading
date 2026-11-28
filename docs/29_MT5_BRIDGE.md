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
- In MT5: Tools → Options → Expert Advisors → "Allow WebRequest for listed URL" → add the
  backend's address. The bridge shows a clear message when this step is missing.

## 4. Steps

| Step | What it adds | Done when |
|---|---|---|
| **0. Connection test** | Pairing, a check-in call carrying account facts and one price, a status view | The owner's terminal shows "connected" and the app shows the demo account |
| **1. Read-only** | Symbol list with each symbol's real settings (digits, contract size, tick value, lot limits, trading hours, swap), live quotes for watched symbols, price-history download into the candle store, positions, orders, account history | The Forex screens run on the broker's symbols and real prices |
| **2. Trading by hand (demo)** | Order ticket: market, limit and stop orders, stop loss and take profit, modify, partial close, close all; rules 1–4 and 7 of section 2 | An order placed in the app appears in MT5 and its result returns to the app |
| **3. Bots (demo)** | Strategy rules on live bars, and Telegram or webhook signals, sending orders through the same path | A deployment on an MT5 symbol trades on the demo account |
| **4. Tools** | Risk-based sizing from the stop, trade manager (breakeven, trailing, profit in steps), price-level rules, bracket orders, journal across brokers | Agreed one by one with the owner |

Each step is useful alone and is verified on the owner's demo account before the next starts.

## 5. What cannot be verified without the owner

The bridge is MQL5 code. It cannot be compiled or run in this repository's test setup. The
backend is tested with a stand-in bridge (`backend/tests/mt5_fake_bridge.py`) that makes the same
calls. The real bridge is compiled by the owner in MetaEditor and checked on a demo account; each
step in section 4 lists what to look for.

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
old. `orders_allowed` is always false in step 0.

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

1. In the app: create an MT5 connection (API now; a screen comes with step 1) and copy the token.
2. On the Mac: find its address on the network shared with the Windows PC, set
   `BACKEND_BIND_ADDR=<that address>` in `.env`, run `make up`.
3. On the Windows PC: copy `mt5/AlgoBridge.mq5` into the terminal's `MQL5/Experts` folder, open
   it in MetaEditor and press Compile.
4. In MT5: allow WebRequest for `http://<the Mac's address>:8000` (section 3).
5. Log in to the **demo** account, drag AlgoBridge onto any chart, paste the token and the
   address into its inputs, and allow algorithmic trading for the EA.
6. The chart corner shows "AlgoBridge: connected". The app's connection shows `online`, the demo
   account and a moving price.

## 9. Open points

- Whether WebRequest calls of about one per second are fast enough for the order path, or
  whether step 2 needs a socket. Decide from step 0 measurements.
- Symbol naming differs per broker (suffixes on names such as EURUSD). Step 1 stores the
  broker's exact name and a cleaned base name beside it.
- Legal position for real-money trading with overseas brokers from India: the owner must check
  it before rule 1 of section 2 is ever changed. Demo accounts are not affected.
