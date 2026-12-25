# OrderFlow — repository analysis

What the platform already has, what OrderFlow can reuse, and what the live data check showed. Checked on 2026-12-25 against the working tree on `main`.

"Sparrow" in the request is this repository (now shown as "Ragent").

## 1. The platform today

| Area | What is there | Where |
|---|---|---|
| Backend | Python 3.11, FastAPI, SQLAlchemy 2, Alembic (last migration `0027_market_ticks`), Pydantic settings | `backend/app` |
| Database | PostgreSQL 16; money as `NUMERIC`, times in UTC | `backend/app/db/models.py` |
| Cache | Redis: limits, sessions, broker session store | `infra/docker-compose.yml` |
| Frontend | React 18, TypeScript, Vite, `lightweight-charts` 4.2, `reactflow`, own token stylesheet, shared parts in `components/ui` | `frontend/src` |
| Navigation | Market switch (India, Forex) and one row of menu items; hash routes | `frontend/src/lib/nav.ts`, `components/shell/AppShell.tsx` |
| Real time | **No server WebSocket.** The browser polls REST. The only WebSocket code is the Flattrade client | `backend/app/live/feed.py` |
| Sign-in | Bearer token, refresh cookie; roles `owner` and `member` | `backend/app/api/deps.py` |
| Strategies | Strict, versioned rule documents 1.0 to 1.7: compare, crossover, groups up to 4 deep, 20 conditions | `backend/app/strategies/dsl.py` |
| Backtests | Bar-based engines for equity, futures, options and Forex; results carry a data snapshot and `bar_source` | `backend/app/backtest`, `app/fno`, `app/fx` |
| Paper trading | Bar-based engine with Indian cost models in INR; `check_entry` has the last word | `backend/app/paper/engine.py`, `paper/risk.py` |
| Forex broker | MT5 bridge, demo accounts only, with approvals and a kill switch | `backend/app/mt5` |
| AI | Provider contract; every number in an answer is checked against supplied facts | `backend/app/ai/explain.py` |
| Indian order flow (C-5) | Recorded broker prints, **estimated** aggressor side, delta, footprint, day profile | `app/market/orderflow.py`, `market_ticks`, `components/MarketFlow.tsx` |
| Checks | ruff, mypy, pytest, eslint, vitest, build, gitleaks | `.github/workflows` |
| Deployment | Docker Compose on the Mac; **the owner's Windows VPS runs natively, without Docker** | `infra/`, `docs/21`, skill `vps-windows` |

## 2. What OrderFlow reuses, and what it does not

| Need | Decision |
|---|---|
| Screens | Reuse the shell, shared parts and tokens. One new menu item, OrderFlow |
| Sign-in, roles, errors, logging | Reuse as they are |
| Volume profile drawing | Reuse `components/chart/volumeProfilePrimitive.ts` |
| Rules | Extend the rule document (schema 1.7) with order-flow conditions; do not build a second rule language |
| Risk | Reuse the existing gate. OrderFlow never opens a position by itself |
| AI | Reuse the provider contract and the number check |
| Recorded files | `pyarrow` is already a dependency |
| C-5 order flow | **Kept separate.** Its side is an estimate from broker quotes in shares; this feed carries the exchange's own side in troy ounces. Mixing the two would mix an estimate with a fact. Shared pure functions (value area, point of control) move to one helper when phase 8 needs them |
| Paper engine | Not reusable as is: it is built around INR costs, Indian sessions and closed bars. See task OF-1201 |

## 3. Integration points

| Point | Change made now | Change later |
|---|---|---|
| `app/main.py` | Router added; the collector stops at shutdown | WebSocket route (phase 4) |
| `app/core/config.py`, `.env.example` | `ORDERFLOW_ENABLED` | Recording limits (phase 6) |
| `app/core/logging.py` | WebSocket frames are never logged at DEBUG (section 5) | – |
| `lib/nav.ts`, `AppShell.tsx` | Menu item OrderFlow | Tabs as each phase lands |
| `app/strategies/dsl.py` | – | Schema 1.7 (phase 10) |
| `app/ai` | – | Order-flow facts (phase 11) |
| `app/paper` | – | USDT costs and a tick-driven fill model (phase 12) |

No existing trading route, engine, table or migration was changed.

## 4. Data source check

Source: Binance USD-M Futures public market data. No account and no key were used.

| Checked | Result |
|---|---|
| Gold contracts found by `GET /fapi/v1/exchangeInfo` | `XAUUSDT` (gold, `TRADIFI_PERPETUAL`, tick 0.01, step 0.001), `XAUTUSDT` and `PAXGUSDT` (tokenised gold). `XAUUSDC` also exists and is left out: another quote currency |
| Chosen | `XAUUSDT`, one unit = one troy ounce, quoted in USDT |
| Depth stream | `wss://fstream.binance.com/public/ws/xauusdt@depth@100ms`: open |
| Trade stream | `wss://fstream.binance.com/market/ws/xauusdt@aggTrade`: open; the exchange states the aggressor |
| Snapshot | `GET /fapi/v1/depth?limit=1000`, request weight 20 of 2,400 a minute |
| Rebuilt book against the exchange's own snapshot at the same update id | Equal in every comparison made, section 6 |

Sources: [snapshot and stream rules](https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams/How-to-manage-a-local-order-book-correctly), [connection rules](https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams).

**What this data is not**

- It is a perpetual future on one exchange. It is not spot XAUUSD, not COMEX gold and not the MT5 broker's price. Funding and a basis separate them.
- An aggregate trade joins several fills at one price from one incoming order. It is not one exchange fill.
- Depth leaves out Retail Price Improvement orders, according to the exchange's documentation.
- The snapshot holds 1,000 levels a side. With a 0.01 tick this can be as little as 10 USD each way. Levels further out are known only after they change. The heatmap must mark that area as unknown, not as empty.

**Not verified**

| Question | Why it matters | Who |
|---|---|---|
| Do the exchange's terms allow long-term storage of this data? | Phase 6 records it. Nothing on the API pages settles it. Read the [terms](https://www.binance.com/en/terms) | Owner |
| Does the feed open from the VPS's network and country? | Access can differ by location | Owner, then OF-103 |
| How does this contract behave at weekends and holidays? | Staleness limits and session figures | OF-103 |
| A second source (Hyperliquid, MT5 broker) | Not examined. The MT5 bridge has never connected on this machine | Later phase |

## 5. Two faults found on the way

1. **Every WebSocket frame was written to the server log when `DEBUG=true`.** With this feed the log would grow without limit. The Flattrade sign-in is also such a frame, and it holds the session token. The log of the running container held no sign-in frame. Frames are now never logged; a test covers it.
2. `MarketDataAdapter.connect` measured the clock difference on a cold connection, which skewed the delay figures. It now uses the quickest of four answers.

## 6. Measurements

Live `XAUUSDT`, 602 seconds, 25 December 2026 from 19:28 IST, on the Mac. **Christmas Day is quiet: treat every volume here as a low figure.**

| Measure | Result |
|---|---|
| Rebuilt book against the exchange's snapshot, best 200 levels a side | Equal in 16 of 16 comparisons. In 14 more attempts no event ended exactly at the snapshot's update id, so there was nothing to compare |
| State | VALID in 1,086 of 1,088 checks; the other two were the start |
| Depth changes applied | 4,092 (about 7 a second) |
| Trades | 437, no id missing |
| Gaps, reconnects, unreadable messages | 0, 0, 0 |
| Arrival delay | 117 ms typical, 156 ms at the 95th percentile |
| Stream size | About 1.9 KB a second, near 160 MB a day as raw text |
| Processor | 0.9% of one core |
| Memory | 72 MB for the whole test process |
| Applying one change | 0.12 ms on average |
| Building the panel's answer | 0.4 ms |

Two shorter runs showed a 95th percentile near 2.9 s. A trace of a third start showed no slow message and no stall in the program, so a short network pause is the likely cause, not a proven one. OF-204 watches it.

Because no real gap happened, repair was proven only with injected faults in the tests.

### Phase 2, the same evening

| Measure | Result |
|---|---|
| Whole book (2,000 levels) against the exchange's, every 5 s for a minute | Equal in 8 of 8 |
| Real outage: network of the test container cut for 42 s | "Not updating", then "Disconnected"; valid again within about 5 s of the network's return |
| Range one snapshot covered | 3,629 to 3,658, about 14 USD each way |
| Server restart with the feed on | Back by itself, no request needed |

These short runs did not see the price reach the edge of a snapshot. That case is proven in tests only. The long run (OF-204) should meet it.
