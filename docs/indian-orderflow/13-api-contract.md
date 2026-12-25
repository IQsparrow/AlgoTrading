# API

All under `/api/v1/india-orderflow`. **Owners only.** Errors use the app's form `{"error": {"code", "message", "details"}}`. No answer contains the token.

| Route | Does |
|---|---|
| `GET /providers` | Each source (`upstox`, `simulated`, `simulated_deep`), its capabilities, and `missing`: what to do before it can start |
| `GET /feed-health` | `enabled`, `running`, `source`, `mine`, `problem`, `not_listed` (names on the watch list that today's contract file does not have), `health` (state, delay, reconnects, faults, every contract) |
| `POST /feed/start` `{"source": "upstox"}` | Starts it and remembers it. Refused without a token, or while another owner's feed runs |
| `POST /feed/stop` | Stops it, also for the next restart |
| `GET /watch-list` | `items`, `chosen` (false: the list everybody starts with), `limit` (the most contracts) |
| `PUT /watch-list` `{"items": [{"underlying": "NIFTY", "future": true, "next_future": false, "strikes_around": 0, "option_expiries": 1}]}` | Replaces the list, most important first; this owner's running feed starts again with it. `strikes_around` null means no options. Refused: an unknown or repeated name, an empty list, or one that could take more than `limit` contracts |
| `GET /order-book?instrument_id=&row=&half=` | The ladder of one contract now, in the form below without `channel`, `type` and `seq` |

`mine` is false when another owner runs the feed. Then `health` is null and every ladder says `STOPPED`: Upstox's data may be shown to the account holder only.

## Live connection: `/ws`

The gold connection's rules (`docs/orderflow/API_DESIGN.md`, section 3), from the same code: the token in the first message and never in the address, same site only, at most 4 open screens a user (gold and Indian together), a new check of the sign-in every minute. A user who is not an owner is closed with code 4403.

```json
{"type": "auth", "token": "…"}
{"type": "subscribe", "channel": "dom", "instrument_id": "NSE_FO:NIFTY:2026-12-29:FUT", "params": {"row": 1, "half": 15}}
```

Answer, whole each time, and only when something changed:

```json
{"channel": "dom", "type": "snapshot", "seq": 1, "instrument_id": "NSE_FO:NIFTY:2026-12-29:FUT", "mode": "LIVE",
 "provider": "UPSTOX_STANDARD", "simulated": false, "status": "PROVIDER_AGGREGATED", "reason": "",
 "best": [240000, 240001],
 "data": {"rows": [[240001, 0, 130, 0, 130, 0]], "imbalance": [[1, "0.67"], [5, null]],
  "figures": {"spread": "0.1", "bid_qty": 650, "ask_qty": 325, "mid": "24000.05", "microprice": "24000.08",
   "weighted_mid": "24000.07", "ratio": "2.00", "imbalance": "0.33"},
  "book_ms": 1798517705000, "last": 240001, "last_qty": 65, "last_ms": 1798517705000, "day_volume": 1300000,
  "open_interest": null, "total_buy_qty": 6500, "total_sell_qty": null,
  "tick_size": "0.1", "lot_size": 65, "levels": 5}}
```

- `best`, `last` and row numbers are in ticks (a row covers `row` ticks from `number × row`); quantities are in units; times are UTC milliseconds.
- A row is `[number, bids, asks, bids to here, asks to here, marks]`. `null` is unknown, not zero. Marks: 1 the bids, 2 the asks are "at least".
- `status` is a quality label (`01-architecture.md`, section 5) or `STOPPED`. `rows` is null when there is nothing that can be shown.
- A field the provider does not send is null.

### Channel `heatmap`

```json
{"type": "subscribe", "channel": "heatmap", "instrument_id": "NSE_FO:NIFTY:2026-12-29:FUT", "params": {"row": 1, "minutes": 15}}
```

`minutes` is 5, 15, 30 or 60; `heatmap_minutes` in the feed health says how many are kept. The outer fields are those of `dom`; `data` is:

```json
{"first": true, "last": false,
 "columns": [{"t": 1798517700000, "first": 239996, "bid": 240000, "ask": 240001, "cells": "…", "last": 240001, "stale": false}]}
```

- The past comes in parts of at most 60 columns: `first` on the first part, `last` on the final one. After that each message holds only new seconds, without those two fields. A new `first` means: forget what was shown.
- `cells` is base64 of unsigned 32-bit little-endian quantities, one for each price row from row number `first` upward. A row that is not there is unknown.
- `t` is the start of the second. A second without a column had no usable book. `stale` means no message for 5 seconds or more.
