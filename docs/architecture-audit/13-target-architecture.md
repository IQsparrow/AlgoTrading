## 18. Recommended architecture

**A. Keep the modular monolith.** No microservices, no message broker.

| Concept | Recommendation |
|---|---|
| **B. Contracts** | Already there: broker, live stack, data adapter, order-flow adapter and provider, AI, strategy document. Add only: **market profile**, **instrument provider reference**, **kill and risk policy**, **engine support table** |
| **C. Market data** | Add a date range to the existing data adapter so history can use it |
| **D. Execution** | Do not force India paper and MT5 into one interface. Share status names, the halt check and audit |
| **E. Strategy** | Keep the document. Do **not** add `onMarketData` code classes |
| **F. Capabilities** | Extend the Upstox `Capabilities` idea; unsupported means a clear refusal before the button |
| **G. Provider registry** | Extend `brokers/registry.py`, chosen per market and data type. No YAML layer yet |
| **H. Shared vs specific** | Shared: auth, config, candles, strategy rules, indicators, costs interface, alerts, UI kit. India: contracts, lots, expiry, margin. Forex: bridge, lots, swaps, sessions. Provider: wire formats only |
| **I. Data models** | Candle plus `source`; instrument plus provider references; keep market extras optional |
| **J. Events** | Not needed. Direct calls are enough |
| **K. Configuration** | Secrets in `.env` or encrypted rows; switches in `.env`; risk and preferences in the database |
| **L. Safety** | One halt rule; cancel resting orders; lock accounts; stale-data gate; reconcile; audit risk changes; alert on MT5 failures |

**M. Target folders** (move only when you are already changing a file)

```
app/platform/   core, db, alerts, audit
app/markets/    profile.py, india/ (fno, live, paper), forex/ (mt5, fx)
app/providers/  flattrade, upstox, binance, anthropic, telegram
app/strategy/   dsl, engine, support.py, indicators, signals
app/testing/    backtest
app/orderflow/  core, gold, india
```
