## 07. End-to-end flows

**B. Login:** `POST /auth/login` → 60-minute token in page memory, plus a 7-day http-only cookie on `/api/v1/auth`. A password change ends all sessions. Roles: owner and member. Ownership checks sampled were consistent. Logout does not revoke the token on the server.

**C. Indian market data**

```mermaid
sequenceDiagram
  participant UI
  participant API
  participant DB
  participant Feed as Flattrade feed
  UI->>API: GET /candles (NIFTY 50)
  API->>DB: no bars? generate SYNTHETIC ones
  DB-->>UI: stored bars
  loop every 3 s
    UI->>API: GET /live/candles
    API->>DB: extend them if purely synthetic
  end
  Feed-->>API: ticks (only if enabled and logged in)
  API->>DB: 1m bars to NIFTY-LIVE (only with deployments)
```

- Provider: Flattrade for real data, a generator for samples. Stored in UTC, shown in IST; buckets start 09:15.
- Limits: 40 calls a second, 200 a minute. Reconnect backs off 1–60 s.
- The token lives in memory and ends about 05:00 IST.
- Gaps: real history is built but no screen calls it; broker time zone and history depth are unconfirmed.

**D. Forex / MT5**

```mermaid
sequenceDiagram
  participant EA as AlgoBridge (terminal)
  participant API
  participant DB
  participant UI
  EA->>API: check-in every ~250 ms (quotes, positions)
  API-->>EA: orders and what data it wants
  EA->>API: history chunks and closed bars
  API->>DB: UTC mid price plus spread
  API->>API: running bots evaluate the closed bar
  UI->>API: candles and quotes with age
```

- Forming bars are refused. An order needs a quote under 3 s old.
- Charts show **mid** prices; the terminal and TradingView show bid.

**E. Broker connection:** add → checked offline → secrets encrypted, never shown again → owner sets it live → login page → token kept in memory. Several rows per user, but **one** active Flattrade session. MT5 allows 5 connections. No India balance (by design).

**F. Strategy creation**

```mermaid
sequenceDiagram
  participant U as You
  participant S as Strategy screen
  participant A as API
  U->>S: blank, template, AI draft or import
  S->>A: validate (after each edit)
  A-->>S: errors beside fields
  U->>S: Save version
  S->>A: POST versions
  A-->>S: new immutable version
```

A strategy holds timeframe, sessions, indicators, entry and exit rules and risk. It names **no market or instrument**; you pick that at run time.

**G–I. Execution, paper and live**

```mermaid
sequenceDiagram
  participant T as You or live runner
  participant E as Paper engine
  participant R as Risk check
  participant DB
  T->>E: step on closed bars
  E->>E: fill pending at next open, then stop, then target
  E->>R: entries only (exits never blocked)
  R-->>E: allow or first broken rule
  E->>DB: order, execution, cash, position
  DB-->>T: screens read the results
```

- **India live:** not implemented.
- **MT5:** closed bar → one decision per bar → approval or auto → checks → queued → terminal → result. No result in 10 s means `unknown`, settled from broker reports.

**J. Backtest**

```mermaid
sequenceDiagram
  participant U as You
  participant S as Backtest service
  participant E as Simulator
  U->>S: version, instrument, dates, capital
  S->>S: load bars, quality gate, choose pricer
  S->>E: decide at bar i, fill at open of i+1
  E-->>S: trades and equity
  S-->>U: metrics, costs, result fingerprint
```

Runs happen inside the request (no job queue). Entry points: `POST /backtests`, `backtest/service.py`.

**K. Visual builder:** a form with rule groups; the graph tab only displays. **L. Options builder:** choose ATM±n and expiry, or a preset (vertical, straddle, strangle, iron condor).

**M. Telegram:** poll → fixed keyword parser → AI only if nothing matches → drop stale and duplicates → **paper** signal. A message can only say enter long, enter short or exit.

**N. AI:** you supply the key; no tools; monthly token budget; answers with numbers not in the data are refused. AI cannot place orders.

**O. Order flow:** exchange socket → sequence-checked book → calculations → WebSocket → screens, with optional recording and replay. A gap marks data invalid rather than filling it.

**P. Notifications:** `alerts/` sends Telegram or email, throttled, held in memory, with no retry. **Nothing is sent for MT5.**
