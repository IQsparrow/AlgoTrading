# Indian OrderFlow — Upstox integration

Facts read from Upstox's own pages on **2026-12-25**. Each has its source. The public contract file was read for real that day (section 5a). Nothing was tested with a real token yet: section 6 lists what only a real session can settle.

## 1. What the documentation says

| Topic | Fact | Source |
|---|---|---|
| Cost | "The standard plan costs nothing"; API subscription is free; the analytics token is free | [rate limits](https://upstox.com/developer/api-documentation/rate-limiting/), [brokerage](https://upstox.com/brokerage-charges/), [analytics token](https://upstox.com/developer/api-documentation/analytics-token/) |
| Account | An Upstox account is needed | [usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/) |
| Feed | Market Data Feed V3 over WebSocket; V2 was switched off on 22 August 2025 | [feed](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/), [announcements](https://upstox.com/developer/api-documentation/announcements/) |
| Opening the feed | `GET /feed/market-data-feed/authorize` with the bearer token returns a `wss://` address that works once | [authorize](https://upstox.com/developer/api-documentation/get-market-data-feed-authorize-v3/) |
| Messages | Binary Protobuf. First `market_info`, then a first picture, then live updates. The server sends ping frames | feed page |
| Requests | JSON sent **as a binary frame**: `{"guid", "method": "sub" / "change_mode" / "unsub", "data": {"mode", "instrumentKeys"}}` | feed page |
| Modes | `ltpc` (last price, time, quantity, close); `option_greeks`; `full` (5 levels, day totals, greeks); `full_d30` (30 levels, Upstox Plus only) | feed page |
| Connections | 2 a user (5 with Plus) | feed page |
| Instruments | Standard: `ltpc` 5,000, `option_greeks` 3,000, `full` 2,000; when modes are mixed 2,000, 2,000 and 1,500 | feed page |
| REST limits | 50 a second, 500 a minute, 2,000 in 30 minutes; HTTP 429 beyond | rate limits |
| Token (login) | OAuth with API key, secret and redirect address; valid until 03:30 the next day; no refresh token is described | [token](https://upstox.com/developer/api-documentation/get-token/) |
| Analytics token | Valid one year, read only, one per account, made on the Developer Apps page; market data, history, option chain and the WebSocket need no static IP with it | analytics token page |
| Static IP | Since 1 April 2026 for order calls only | [circular](https://upstox.com/developer/api-documentation/announcements/algo-trading-circular/) |
| Contract list | `NSE.json.gz`, `BSE.json.gz`, `MCX.json.gz`, `complete.json.gz` under `assets.upstox.com/market-quote/instruments/exchange/`, renewed about 06:00 | [instruments](https://upstox.com/developer/api-documentation/instruments/) |
| Contract fields | `instrument_key`, `segment`, `exchange`, `instrument_type` (FUT, CE, PE, INDEX), `trading_symbol`, `lot_size`, `tick_size`, `expiry`, `strike_price`, `underlying_key`, `underlying_symbol`, `weekly`, `freeze_quantity`, `exchange_token` | instruments page |
| Segments | `NSE_EQ`, `NSE_INDEX`, `NSE_FO`, `BSE_EQ`, `BSE_INDEX`, `BSE_FO`, `MCX_FO` and others | instruments page |
| Candles | 1 to 300 minutes, hours, days, weeks, months; minutes from January 2022; open interest is in each candle | [history](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/) |
| Expired contracts | Upstox Plus only | rate limits |
| Storing data | Allowed for private use, "including bid and ask depth", with no time limit | usage policy |
| Showing data | **Not** to other users of a site or app; no passing on of raw data | usage policy |

## 2. The message, field by field

From the official [`MarketDataFeed.proto`](https://assets.upstox.com/feed/market-data-feed/v3/MarketDataFeed.proto).

| Message | Fields |
|---|---|
| `FeedResponse` | `type` (`initial_feed`, `live_feed`, `market_info`), `feeds` (instrument key to `Feed`), `currentTs`, `marketInfo` |
| `LTPC` | `ltp` last price, `ltt` last trade time, `ltq` last traded quantity, `cp` close price, `iep`, `ctsVwap` |
| `Quote` | `bidQ`, `bidP`, `askQ`, `askP` |
| `MarketFullFeed` | `ltpc`, `marketLevel` (list of `Quote`), `optionGreeks`, `marketOHLC`, `atp` average price, `vtt` volume today, `oi`, `iv`, `tbq` and `tsq` total buy and sell quantity, and closing-auction fields |
| `IndexFullFeed` | `ltpc`, `marketOHLC` (an index has no depth) |

**Not in the message:** a sequence number, the side of a trade, the number of orders at a level, a list of trades. Prices are floating-point numbers.

## 3. Where the pages disagree

| Point | Page | File or other page | Plan |
|---|---|---|---|
| Name of the 5-level mode | `full` | The `.proto` lists `full_d5`, and no `full` | Send what the page says; read the mode the server answers with |
| `option_greeks` | "only option greeks" | The sample holds price, one level, volume and OI too | Not used at the start |
| Plus connections | 5 | The Plus page's FAQ says 3 | Not needed: we use 1 |

## 4. Not found in the documentation

- Whether every trade is sent, or how often an update comes.
- Whether an update holds all five levels each time.
- An answer message to `sub`.
- A price for Upstox Plus.
- The general Terms of Use were not read (only the API usage policy).

## 5. How we connect

1. **Token.** The owner makes an **analytics token** on Upstox's Developer Apps page and pastes it once in Settings > Connections > Upstox. It is stored encrypted. It is read only, so no order can be sent with it, and it lasts a year, so no morning login is needed. The app never sees the Upstox password or a login code.
2. If the analytics token turns out not to open the feed, the fallback is the normal login on Upstox's own page each morning, the way Flattrade works today. Login codes are never automated.
3. **One connection**, mode `full`, at most 20 instruments at the start (the limit is 2,000).
4. **Address.** Ask for a fresh feed address before every connect; it works once.
5. **Reconnect** after 1, 2, 4 ... 60 seconds, then subscribe again to the same list. A 401 stops the retries and says "token ended"; a 429 waits as told.
6. **Stale:** no message for 5 seconds in market hours. Outside market hours the feed is "Market closed", not stale.
7. **Contracts.** Download `NSE.json.gz` once a day after 06:00 and at start. The current-month NIFTY and BANKNIFTY futures and the at-the-money NIFTY options are found from it. No contract code is written in the program.
8. **Numbers.** A price becomes whole ticks with the contract's tick size; a price off the grid is refused, not rounded quietly.

## 5a. The contract file, read for real on 2026-12-25

The public `NSE.json.gz` was read in memory by the new code (no token, nothing saved): 90,129 rows, 3,813 kept for NIFTY, BANKNIFTY, RELIANCE, HDFCBANK and SBIN, none skipped.

| Question | Answer |
|---|---|
| Unit of `tick_size` (not stated in the pages) | **Paise.** `5.0` is 0.05 rupees, `10.0` is 0.10, `20.0` is 0.20 |
| Tick sizes seen | NIFTY future 0.10, BANKNIFTY future 0.20, all options 0.05 |
| Lot sizes seen | NIFTY 65, BANKNIFTY 30. HDFCBANK has 650 and 750 in one file, so a lot size belongs to the contract and is never assumed from the name |
| Current futures that day | Expiry 29 December 2026, then 25 January and 23 February 2027 |
| NIFTY option expiries | Weekly: 29 December, 5, 12 and 19 January |
| `expiry` | The last second of the day in India, in milliseconds |

## 6. What only a real session can settle

| Question | How |
|---|---|
| Does the analytics token open the WebSocket? | First connect |
| `full` or `full_d5`? | First subscription |
| Are all five levels in every update? | Count levels over a session |
| How many updates a second for a NIFTY future? | Measure 30 minutes; storage and processor estimates follow from it |
| Is every trade visible? | See `09-feed-capability-validation.md` |
| Does it work from the VPS? | Owner, on the VPS |

## 7. What the owner has to do

1. Have an Upstox account with API access.
2. Create an app on the Developer Apps page and make the analytics token.
3. Paste it in the Connections screen once that screen exists (phase 1). **Not in chat, not in a file.**
