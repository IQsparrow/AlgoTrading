## 09. External integrations

| Provider | Purpose | Behind an interface? | Replace | Risk |
|---|---|---|---|---|
| Flattrade | India quotes, history, contracts | Live yes (`LiveStack`); **history no** | Hard | High |
| MT5 bridge | Forex data and demo orders | No (own HTTP protocol) | Hard | High |
| Binance | Gold order flow | Yes (`MarketDataAdapter`) | Easy | Medium |
| Upstox | India order flow | Yes (`Provider`, capabilities) | Easy | Low–medium |
| Anthropic | AI | Yes (provider contract) | Easy | Low |
| Telegram, SMTP | Signals, alerts | Partly | Easy | Low |
| NSE bhavcopy | Heatmap, daily F&O (your upload) | Parser | Medium | Low |

**Your questions**

| Question | Answer |
|---|---|
| Swap a provider without rewriting strategies? | Yes. Strategies only see candles |
| Different providers for history and live? | Not in general |
| One provider per market? | Yes |
| Execute with one, get data from another? | Only as India paper |
| Several accounts at one broker? | MT5 yes; Flattrade one active |
| Credentials separated? | Yes |
| Provider formats leaking in? | Yes: `live/quotes.py` parses Flattrade keys; history names Flattrade endpoints |

