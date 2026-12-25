## 05. Feature inventory

**V** tests pass (not proof on a real feed) · **U** built, unproven on real data · **P** partial · **M** mock or sample · **N** not implemented

| Module | Feature | Status | External | Evidence | Missing |
|---|---|---|---|---|---|
| Authentication | Sign-in, 7-day renewal, roles | V | – | `core/security.py`, `api/auth.py` | Login throttling |
| Dashboard | Home per market | V | – | `home/`, `HomeScreen.tsx` | Combined view |
| Indian market | Contracts and underlyings | V | Flattrade files | `fno/master_files.py` | BSE stock derivatives |
| Indian market | Live quotes, chain, depth | U | Flattrade | `live/` | Market-hours proof |
| Indian market | Real history | P | Flattrade | `data/broker_history.py` | No screen calls it |
| Forex | MT5 bars, quotes, account | V, walked | MT5 | `mt5/` | DST offset check |
| Forex | Sample pairs | M | – | `fx/` | – |
| Market data | Synthetic and CSV ingest | V / M | – | `data/synthetic.py` | Per-bar source |
| Brokers | Encrypted connections | V | – | `brokers/service.py` | India balance |
| Terminal | MT5 order ticket | V, walked | MT5 | `Mt5OrderTicket.tsx` | – |
| Terminal | India manual order | N | – | no route | Order and close |
| Charts | Timeframes, types, drawings, replay | V | – | `ChartPanel.tsx` | – |
| Watchlists | India (browser), MT5 (server) | P | – | `lib/watchlistStore.ts` | Server storage |
| Strategies | Versioned rule document 1.0–1.7 | V | – | `strategies/dsl.py` | Capability list |
| Visual builder | Form builder; view-only graph | P | – | `StrategyStudio.tsx` | Node editing |
| Code strategies | – | N | – | – | By design |
| Options builder | Selector and leg presets | P, backtest only | – | `lib/legs.ts` | Payoff chart |
| Indicators | EMA, SMA, RSI, ATR, VWAP, MACD (+3 chart only) | V | – | `indicators/registry.py` | – |
| Smart Money Concepts | Price gaps and structure (order flow) | P | – | `orderflow/` | Chart concepts |
| Order flow | Gold | V, live run open | Binance | `orderflow/` | Phase 13 |
| Order flow | India Upstox DOM | M | Upstox | `india_orderflow/` | Real feed, recording |
| Order flow | India recorder (older) | U | Flattrade | `market/orderflow.py` | First real session |
| Liquidity | Heatmap and walls (gold) | V | Binance | `orderflow/` | – |
| AI / ML | LLM draft, explain, parse, analyst | U | Anthropic | `ai/` | ML, news, vision: N |
| Telegram | Reader, paper signals | U | Telegram | `telegram/` | Real bot proof |
| Paper trading | India deployments | V | – | `paper/` | Close position |
| Paper trading | Order flow (USDT) | V | Binance | `orderflow/paper.py` | Commit |
| Live trading | MT5 demo manual and bots | V, partly walked | MT5 | `mt5/` | Resting-order control |
| Live trading | India real | N | – | guard test | By design |
| Backtesting | Indian, Forex, MT5 symbols, sweep, compare | V | – | `backtest/`, `fx/` | Walk-forward |
| Risk | Three separate engines | P | – | §14 | One policy |
| Orders/positions | Per market | P | – | `paper/`, `mt5/` | §22 |
| Portfolio | Tiles only | P | – | – | Page |
| Alerts | Telegram and email | P | SMTP, Telegram | `alerts/` | None for MT5; no price alerts |
| Analytics | Metrics, daily summary, bot results | P | – | `backtest/metrics.py` | Portfolio analytics |
| Journal | India paper | P | – | `JournalScreen.tsx` | Notes are browser-only |
| Screeners | Heatmap movers only | N | – | – | – |
| Settings | Connections, risk, charges, calendar, users | V | – | `components/shell/` | – |
| Infrastructure | Compose, CI, backup | P | – | `infra/` | §14 |

