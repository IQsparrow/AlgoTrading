# Ragent — User Guide

How to use the app, from first start to an F&O backtest and a paper deployment.

> **Paper only.** Ragent never places a real order on the Indian side. Forex orders go only to an MT5 **demo** account, and only when you switch them on. A good backtest does not prove a strategy will make money.

---

## Contents

1. [Start the app](#1-start-the-app)
2. [The screen layout](#2-the-screen-layout)
3. [Data: what is real and what is sample](#3-data-what-is-real-and-what-is-sample)
4. [Markets: watchlist, option chain, heatmap, depth and flow, underlyings](#4-markets-watchlist-option-chain-heatmap-depth-and-flow-underlyings)
5. [Chart](#5-chart)
6. [Strategies: build a rule set](#6-strategies-build-a-rule-set)
7. [Backtest F&O step by step](#7-backtest-fo-step-by-step)
8. [Read the backtest result](#8-read-the-backtest-result)
9. [Sweep and Compare](#9-sweep-and-compare)
10. [Paper trading (Automation)](#10-paper-trading-automation)
11. [Activity: journal and daily summary](#11-activity-journal-and-daily-summary)
12. [Forex and MT5](#12-forex-and-mt5)
13. [Settings](#13-settings)
14. [Rules the app always follows](#14-rules-the-app-always-follows)
15. [Common problems](#15-common-problems)

---

## 1. Start the app

On a fresh machine:

```bash
cp .env.example .env
```

```bash
docker compose -f infra/docker-compose.yml up --build
```

Create the first (owner) user once:

```bash
docker compose -f infra/docker-compose.yml exec backend python -m scripts.create_owner
```

Open **http://127.0.0.1:5173** and sign in. The API health check is at http://127.0.0.1:8000/health.

Keys (broker, Telegram, AI) are never typed into `.env` by hand from this guide: enter them under **Settings › Connections**, where they are stored encrypted.

---

## 2. The screen layout

```
┌──────────────────────────────────────────────────────────────┐
│ (R)  India | Forex     Kill switch   🔔   OWNER               │  header
│ status chips: broker, feed, market open/closed               │
│ Home  Markets  Chart  Strategies  Backtests  Automation ...  │  menu
├──────────────────────────────────────────────────────────────┤
│                       page content                           │
└──────────────────────────────────────────────────────────────┘
```

- **India / Forex** switches the whole app between the two markets. Each has its own menu.
- **Kill switch · paper** (India) stops every new paper entry, on every account and OrderFlow paper run. Exits still run.
- **Kill switch · MT5** (Forex) refuses every new MT5 order and cancels the resting orders the app placed. Open positions are kept; orders you placed in the terminal are left alone. The two switches are separate.
- Banners appear only when something needs you now (session expired, kill switch on, feed down).
- A **?** next to a title opens a short explanation of that screen.
- Every address can be bookmarked, for example `#/india/backtests/runs` or `#/forex/settings/risk`.

| Menu (India) | What it is for |
|---|---|
| Home | Account at a glance: equity, today's P&L, running deployments |
| Markets | Watchlist, option chain, heatmap and movers, market depth and order flow, list of F&O underlyings |
| Chart | Candles, indicators, drawings, bar replay |
| Strategies | Build, check and version rule sets |
| Backtests | Run, Sweep, Compare |
| Automation | Paper deployments, Telegram signals |
| Activity | Journal, daily summary |
| Tools | Charges calculator |
| Settings | Connections, risk limits, charges, alerts, users, account |

---

## 3. Data: what is real and what is sample

Every chart, chain and backtest result carries a label: **REAL** or **SYNTHETIC**. The two are never mixed in one series.

| Data | Where it comes from |
|---|---|
| Contract list (all F&O underlyings, expiries, strikes, lot sizes) | Flattrade's public contract files, imported daily at 08:30 IST. **Settings › Connections › Brokers › Contract files › Refresh now** imports them on demand. |
| Live prices | The Flattrade feed, after you log in to Flattrade that day. Ticks become 1-minute bars marked REAL. |
| Older history | Fetched from the broker when you are logged in. *Status: the broker's history calls failed in the 10–11 Dec 2026 checks, so history depth is not confirmed yet (docs/20 §15).* |
| Your own files | **Chart › Import CSV bars for this series** (owner only). |
| Sample names | NIFTY, BANKNIFTY and three stocks have a labelled **SYNTHETIC** sample so you can try every feature offline. |

**What this means for F&O backtests today:** a backtest on REAL data needs real bars stored for the range you pick (from the live feed or a CSV import).

**Once the contract files are imported**, sample futures and option premiums are no longer used (the two are never mixed). NIFTY futures and option backtests are then refused until real bars are stored ("no real premiums", "no real bars", or "no lot size effective on <date>"). Index and equity backtests still run on the stored sample bars and say SYNTHETIC. To try F&O on sample data, use the sample-data copy below.

### The sample-data copy (try F&O backtests)

A second copy of the app with its own database. It holds no broker keys, never downloads the contract files, and every result in it says SYNTHETIC.

```bash
make sample-up
```

Open **http://127.0.0.1:5175** (type `127.0.0.1`, not `localhost`: that keeps its sign-in apart from your main app) and sign in with the seed login in `backend/scripts/seed.py`. Stop it with:

```bash
make sample-down
```

Its data is kept between runs. Strategies and runs are separate from your main app. In it:

- **Options:** pick an index or stock (NIFTY 50, BANKNIFTY, RELIANCE) and a strategy with an option selector or legs.
- **Futures:** filter Instrument to **Futures** and pick the contract; use `continuous` to roll across expiries.
- **Lots:** set it (for example `1`) if a strategy's fixed quantity is not a whole number of lots.
- The first futures run is slower while the sample bars are generated.
- After changing code, run `make sample-up` again.

---

## 4. Markets: watchlist, option chain, heatmap, depth and flow, underlyings

**Watchlist** (`Markets › Watchlist`): your instruments with live quotes. First use adds NIFTY 50, NIFTY BANK, NIFTY FIN SERVICE, NIFTY MID SELECT, SENSEX and INDIA VIX. Search to add more; the segment filter narrows to All segments, Indices, Equity, Futures or Options.

**Option chain** (`Markets › Option chain`): read only.

1. Pick an underlying (search by name; Indices or Stocks; NSE or BSE).
2. Pick a mode:
   - **Live (stored real quotes, every 3 s)**: needs a Flattrade login.
   - **As-of snapshot (synthetic)**: sample names only. Pick an **As of** date.
3. Pick an **Expiry** tab and **Strikes each side** (1–40).
4. Click a strike to see its Greeks (delta, gamma, theta per day, vega, IV). Put/call ratio, max pain and the futures price show when the live quote has them.

**Heatmap** (`Markets › Heatmap`): stocks as tiles, sized by turnover and coloured by the day's change (green up, red down, in steps at 0.5, 1, 2 and 3 %), with **Top gainers**, **Top losers** and **Most active** below. Click a tile or a name to open it on the chart.

1. Get the data (owner, once per trading day, free): on nseindia.com open **All Reports › Equities**, download **CM - UDiFF Common Bhavcopy Final (zip)**, then on the Heatmap screen open **Import the NSE end-of-day file**, choose the .zip and click **Import**. The app never downloads from NSE itself. Importing a day again replaces it. A file that is not that report is refused with the reason.
2. Pick the stocks: **F&O stocks**, **All NSE stocks** (the 250 largest by turnover) or your active **Watchlist**.
3. The line beside the picker shows the file's date, how many stocks rose and fell, and **End of day** or **N live**. In market hours, a stock the live feed is already streaming (for example one on your watchlist) shows its live price; the others show the file's close.
4. On a small screen only the largest stocks get a tile; the three lists always cover them all.

**Depth and flow** (`Markets › Depth and flow`): the order book of one instrument and its order flow. Both need the live feed (`LIVE_FEED_ENABLED=true` and today's Flattrade login, section 13); they cost nothing extra. Pick a future, an option or a stock; an index is not traded, so it has neither.

- **Market depth** (left): the five best buy prices (bids) and sell prices (asks) with the quantity and the number of orders at each, and the total quantity waiting to buy and to sell. The badge says **Live**, **Not updating** (market closed or feed away) or **No book**, with the reason.
- **Order flow** (right): how much volume was bought and how much was sold, bar by bar.
  1. The owner presses **Record trades** for the instrument, before the market opens. Up to 10 instruments can be recorded at once. Nothing is recorded before that, and a past day cannot be filled in later.
  2. While the feed runs in market hours (09:15 to 15:30 IST) the app stores each trade update. The list at the bottom shows every recorded instrument and how many it stored today.
  3. Pick the **Bar** size (1 minute to 1 hour) and the **Day**. You get: buy volume, sell volume and **Delta** (buy minus sell) for the day; a chart of each bar's delta with the running total below; the bars as a table; the **Footprint** of the bar you pick (buy and sell volume at each price, **POC** = the most traded price); the **Day profile**; and the latest prints.
  4. Buy and sell are estimates. The broker sends updates, not every single trade: a trade at or above the asking price counts as a buy, at or below the bid as a sell. Use it to see pressure, not as an exact count.
  5. **Stop recording** keeps what was stored. Recorded trades are deleted after 30 days (`TICK_KEEP_DAYS` in `.env`; 0 keeps them all). The panel warns if the feed cannot stream a recorded instrument or a write failed.

**Underlyings** (`Markets › Underlyings`): every F&O name from the contract files, with today's lot size, lot size per expiry, expiries and strike step. "Not tradable" marks names such as INDIA VIX.

**OrderFlow, India** (`India › OrderFlow`, owner only): the live order book of the futures, options and shares on your watch list, on the free Upstox feed. More tabs follow (`docs/indian-orderflow/`).

1. On Upstox's Developer Apps page, make an **analytics token**. It is read only and lasts one year. Never send it to anyone or paste it in a chat.
2. `Settings › Connections › Brokers › Add broker`, choose `Upstox (market data for order flow)`, paste the token, leave the plan on standard, `Save`.
3. `India › OrderFlow`, source `Upstox`, `Start`. In market hours the contracts turn `Good`; outside them there is nothing to receive.

The tab `DOM` is the price ladder: buyers on the left, sellers on the right, highest price on top.

- `Total` adds up the quantity from the best price to that row. `Show` switches between quantity and lots.
- `?` is a price beyond the five the feed sends: unknown, not empty. The yellow edge marks the last traded price.
- `Price row` puts several prices in one row; a `+` then means "at least this much".
- `Pause` holds the picture. After scrolling, `Back to the price` finds the market again.
- `Stale` means no message for 5 seconds. A quiet option can be stale without a fault.
- No order can be placed here, and the balance of the book is not a forecast.

The tab `Heatmap` shows the same order book over time: each column is one second, stronger colour means more quantity, green for bids and red for asks.

- Stripes are prices the feed does not send, or seconds without data: unknown, not empty. With the free feed the picture is a thin band, five prices a side.
- Point at a cell to read time, price, quantity and lots. The wheel or the buttons zoom; drag to move; `Back to live` follows the market again.
- `Hide below` leaves only larger quantities. `Candles` draws the price on top. The yellow strip at the bottom marks a contract that was quiet for 5 seconds or more.
- It begins when the feed starts and keeps the last hour. Stopping the feed or saving the watch list empties it. Earlier days come with the recording.

The tab `Watch list` is where you choose what the feed follows. It starts with NIFTY and BANKNIFTY.

- `Add a name` finds any F&O index or share. `Futures`: this month, next month or both. `Options`: the call and put nearest the market price, `±1` adds one strike above and one below.
- At most 20 contracts together; the count is at the top. Press `Save`. A running feed starts again with the new list.
- You never choose an expiry date: the app takes the current contracts each day.

The tab `Feed health` shows the state, delay and faults of every contract.

- To look at the screens now, choose `Simulated Indian market` and press `Start`. Its prices are made up and marked `SYNTHETIC`. `Simulated paid feed` shows how 200 levels would look.
- `Token ended` means Upstox refused the token: save a new one, then press `Start`.
- The feed starts again after a server restart until you press `Stop`. Stop it before you delete the Upstox connection.
- Upstox gives five bids and five asks and no single trades, so footprint, delta and CVD are not shown.
- Upstox does not allow showing its data to other people, so other users cannot open this screen.

**OrderFlow, Forex** (`Forex › OrderFlow`, first version): the live order book, delta and CVD of gold. The owner picks a source and presses `Start`. `Binance USD-M Futures` is the real `XAUUSDT` perpetual: a futures contract on one exchange, not spot XAUUSD. `Mock gold` is made-up data and shows `SYNTHETIC`. Pick the contract beside the source. If an update is lost, the prices disappear until the book is rebuilt, and `Faults of the feed` lists what happened. No order can be placed, and nothing is stored unless recording is on (tab `Data health`). The feed starts again after a server restart until the owner presses `Stop`. Plan: `docs/orderflow/`.

The tab `Delta and CVD` draws price, delta and CVD for bars of 1 second to 1 hour. Delta is what aggressive buyers bought minus what aggressive sellers sold. CVD adds it up: `Today` from 05:30 IST (00:00 UTC), `Rolling` over the last minutes or hours, or since the feed started. Move over the chart to read one bar. A shaded or `partial` bar has missing trades or was not fully covered. The screen keeps its bars in memory only, so a server restart begins again. `Large trades` lists trades bigger than 99 in 100 of the 2,000 before them: how big, not who.

The tab `Heatmap` draws the resting orders: time runs to the right, price goes up, and a brighter row holds more. Each column is the order book at the end of one second. Circles are trades, green for bought and red for sold, larger for more; when you zoom out, one circle holds several seconds and is split by its shares. Striped areas were not covered by the feed: unknown, not empty.
- **Move:** drag the chart, or use the arrow keys. `Back to live` returns to the newest second; `Pause` holds the picture.
- **Zoom:** scroll for time; scroll with Shift, or over the prices, for price. The buttons do the same.
- **Read a cell:** point at it. `Largest resting rows now` lists the ten biggest as text.
- **Settings:** price row, history (up to 60 minutes), colour scale, colour, trades. `Save picture` downloads a PNG with contract and time on it.
The screen keeps the last hour in memory only, so a server restart begins again. A bright row is a quantity someone shows; it can be withdrawn at any moment and does not say who placed it.

The tab `Footprint` shows what was traded at each price inside each bar. In `Sold × bought` the left number was sold by aggressive sellers and the right one bought by aggressive buyers; `Volume` and `Delta` show the sum and the difference. Volume and delta of the whole bar stand below it.
- **Outlined row:** the most traded one of the bar (POC).
- **Coloured half:** that side stands out. `Diagonal` compares buying with the selling one row lower, and selling with the buying one row higher; `Same row` compares the two numbers of a row. `At least` and `From` set how many times larger and how large it has to be. Three or more in a row are drawn stronger.
- **Move, zoom, pause, save:** as in the heatmap. An arrow marks a bar outside the prices shown. Press a bar to list its rows as text below.
- A shaded or `partial` bar has missing trades or was not fully covered. The screen keeps one day, in memory only.

The tab `DOM` is the price ladder: resting bids and asks in the middle, what was sold and bought at each price outside. Choose the price row, the rows each side and the time over which trades count. `Balance of the book` compares the bids and asks of the best 5, 10 and 20 levels. A question mark is a price the exchange did not send: unknown, not empty. It only shows; there is no order button.

The tab `Volume profile` counts how much was traded at each price. The profile stands at the right of the chart: a longer row traded more.
- **POC** is the price row that traded most. The **value area** holds 70% of the volume around it, from `Value area low` to `Value area high`. The amber line shows where the POC was at each moment of the day.
- **VWAP** is the average price of all trades, weighted by quantity, from 05:30 IST (00:00 UTC). Press a bar, or type a time, to start a second one there (`Anchored VWAP`, dashed).
- **Profile of:** today, what is on screen (it follows when you move or zoom the chart), or a time you choose, up to 24 hours.
- With recording on, a server restart does not cut the day. `Partial` means that trades are missing or were not recorded. The replay has the same view.

The tab `Data health` records the feed. The owner presses `Switch on` once; from then on the feed is recorded whenever it runs, also after a server restart. `Switch off` ends it.
- **What is kept:** every order book update and trade for 14 days, the heatmap by the second for 7 days, minutes for a year. `Pin` keeps a recording for good.
- **Disk:** the screen warns under 10 GB of free space, and recording ends under 5 GB. The files are in `data/orderflow` in the project folder. Three hours of gold took about 4 MB.
- **Backup:** `python -m scripts.orderflow_backup --to <folder>` (from `backend`, or inside the backend container) copies each finished recording file once and makes a database dump. Running on a server and restoring: `docs/orderflow/DEPLOYMENT.md`.
- **Recordings:** each start of the feed is one. Press the number under `Faults` to see what went wrong. `Interrupted` means that the server stopped suddenly; only the last seconds are lost. The time between two recordings is listed as `Not recorded`.

The tab `Walls and gaps` shows large resting orders and what became of them.
- **Wall:** a quantity larger than 99% of the levels within 5.00 of the price, for 5 seconds or more. Green is buy orders, red is sell orders; a pale line has ended.
- **Traded or withdrawn:** when a wall gets smaller, the app compares it with the trades at that price. What did not trade was withdrawn. `Not known` means that data was missing.
- **Score:** size, time and nearness, up to 100. It says how much a wall stands out, not what the price will do.
- **Price gap** (fair value gap): a space that a bar jumped over. It gets smaller as trades come back into it.
- **BOS** and **CHoCH:** a close beyond the last swing, with the trend or for the first time against it.
- **Candidates:** a divergence (new price extreme, but not in the CVD) and absorption (much one-sided volume, and the price hardly moved). They are patterns to look at, not signals.
- **Alerts:** the owner chooses which changes of walls send a message. Without Telegram or email on the server they are only listed on this tab. They place no order.
- The public order book does not show who placed an order or what is hidden. After a server restart the list of walls begins again; the replay of that day still has them.

The tab `Strategy check` checks your own rules against the live gold data. It buys and sells nothing.
1. Under `Forex › Strategies`, make a strategy and press `Add order-flow rule` (section 6.2). Save it.
2. Press `Check on order flow` there, or pick the strategy and its version on this tab.
3. The top shows whether the entry and exit rules are met at the last finished bar. Below, each rule stands in words with its reading. `Not known` says what is missing; such a rule counts as not met.
4. `When the rules came to hold` lists the bars at which rules became true. Press `Show` to see the readings of that bar.
- **Alert:** the owner can press `Alert me for …` to be told when the entry rules become true on the live feed. One version is watched at a time. Without Telegram or email on the server, alerts are only listed on this tab.
- `Today` figures (CVD of the day, VWAP, POC, value area) need every trade since 05:30 IST, so they stay `Not known` on a day whose recording began later.
- After a server restart, rules on the order book and on walls begin again; a replay of that day has them all.
- The ordinary backtest, the sweep, MT5 bots and chart signals do not take order-flow rules. Use the tab `Paper trading` for them (below).

The tab `Paper trading` tries a strategy with order-flow rules without real money. Nothing is sent to an exchange, and the money is in USDT, apart from your INR paper accounts.
1. Pick the strategy and `Trade on`: `Live feed from now on` (it keeps running, also while you are away, and goes on after a server restart) or `Backtest` on one recorded day or all recorded days (up to 14 days). A backtest can read only recording files that are closed (the end of an hour, or a restart).
2. Under `Costs and limits` you can change the fee, slippage, delay, funding, leverage and loss limits. The fee (0.05 % a side) and funding (0.01 % every 4 hours) are assumptions; check your own rate at the exchange. Size, stop and target come from the strategy.
3. Press `Start paper trading` or `Run the backtest`. The run shows the net result, trades, costs and largest fall, an open position, and each trade with the figures at its entry and at the last bar before its end. `Refused and noted` lists entries the risk check refused. `Open in replay` opens the entry in the Replay tab.
4. Time with no recorded order book is named. Nothing opens in it, and an open position waits. Fills are on the perpetual's order book, not on spot XAUUSD.
5. `Review these trades` asks the AI to read the report and the last 12 trades (needs an AI key; uses tokens). It looks back and does not forecast. `Delete` removes a run.
Live paper and a backtest of the same time give the same trades.

The tab `AI analyst` explains the last 12 bars in plain words. It needs an AI key (`Settings › AI`); each question uses tokens of your own AI account.
1. Pick the bar length. If you like, pick a strategy to have its rules explained, or type a question.
2. Press `Explain the order flow`. The answer says what the figures show, what supports it, what speaks against it, and how sure it is. The figures behind each point stand under it.
3. `Figures the AI reads` is the table the AI gets, counted by the app. It works without a key. Nothing else is sent except your question.
- The app checks every number and time in the answer against that table. An answer that fails twice is not shown, only the reasons. The app cannot check the reasoning, so read it as an idea to test.
- It does not forecast and gives no advice to trade. While the data cannot be trusted, there is no reading. Answers are not saved.

The tab `Replay` plays a recorded day on the same screens (heatmap, footprint, DOM, delta and CVD, volume profile, walls and gaps, strategy check, AI analyst). It is marked `REPLAY` and has nothing to do with the live feed, which runs on.
- **Open:** choose the day and press `Open`. It starts paused, ten minutes after the beginning. An hour can be replayed once it is over.
- **Play:** `Play`, `Pause replay`, one minute back or forward, or drag the slider. Speed 1× is as it was; 60× shows an hour in a minute.
- **The strip above the slider** shows which parts of the day were recorded. A long space without data is jumped over, and the screen says so.
- `Hold picture` stops only the chart; `Back to the replay` returns to the replay's moment.
- A replay shows only what was known at that moment. It closes when you leave the tab.

---

## 5. Chart

1. Pick an instrument and a timeframe. The quick row holds your starred timeframes; the **⌄** menu has every one:
   - minutes: 1, 2, 3, 4, 5, 10, 15, 25, 30, 45, 75, 125; hours: 1, 2, 3, 4; days: 1D, 1W, 1M, 3M, 6M, 12M;
   - **Custom**: any number of minutes (1 to 375) or hours (1 to 6);
   - click a star to add or remove a timeframe from the quick row (saved in this browser).
   Bars start at 09:15 IST each day and never cross into the next day, so the last bar of a day can be shorter (75m: 09:15, 10:30, 11:45, 13:00, 14:15). Custom timeframes are for Indian instruments; Forex keeps its MT5 timeframes.
   Strategies, backtests and paper trading use the standard timeframes (1m, 3m, 5m, 15m, 30m, 1h, 1d) only.
2. **Chart style** (the button after the timeframes): candles, hollow candles, Heikin Ashi, OHLC bars, line, area or baseline; price scale normal, logarithmic or percent; invert scale. Each chart pane keeps its own style. Heikin Ashi only changes the drawing: the legend shows real prices with an "HA candles" tag, and fills never use Heikin Ashi prices.
   **Volume profile** (same menu): bars at the right of the chart showing how much volume traded at each price, for the bars on screen. The amber row traded the most (point of control); the brighter band around it holds 70 % of the volume (value area). It is an estimate from bars, not from individual trades, and strategies do not use it.
3. Add indicators from the indicator bar (EMA, SMA, RSI, ATR, MACD, VWAP).
   **Trendline Breaker** (side panel › **Info**, on the Indian chart and the Forex chart alike): tick **Show on chart** to draw its resistance and support lines and its B, S, TP, SL, X and CLOSE markers.
   - The lines cover every bar the chart has loaded, from the oldest to the newest; scroll back to load more and they follow.
   - **From (IST)** and **To (IST)**: show only that period, then **Apply**. **All bars** clears both.
   - **Show lines** off keeps only the markers; **Show markers** off keeps only the lines.
   - On the Indian chart this is a drawing only: it places no order and no paper trade. Bots that trade it exist for Forex (MT5 demo) only.
4. **Draw** with the tool rail on the left of the chart. A button with several tools opens a list:
   - **Lines:** trend line, ray, info line, extended line, trend angle, horizontal line and ray, vertical line, cross line, arrow, parallel channel, pitchfork. **Fibonacci and Gann:** retracement, extension, Fibonacci fan, Fibonacci time zones, Gann fan. **Patterns:** XABCD, ABCD, head and shoulders.
   - **Long position / Short position:** click the entry price. A green box runs to the target and a red box to the stop; drag the dots to set them. The labels show the prices, points, percent, reward to risk, and whether later candles hit the stop or the target. It is a drawing only: no order is placed.
   - **Price range, date range, date and price range:** drag; the box and its numbers stay on the chart.
   - **Brush, highlighter, rectangle, circle, ellipse, triangle, path** (click each corner, double-click to finish). **Text, callout** (drag from the point to where the words go, then type), **price label, symbols.** **Measure:** drag to read the change, percent, bars and time; it is not kept. **Zoom in:** drag across the candles you want to see.
   - **Change how a drawing looks:** choose the cursor and click the drawing. A small bar appears over the chart: five colours, line width, line style (solid, dashed, dotted), a copy and delete. Drag the drawing to move it, or drag one of its dots to reshape it.
   - Below the tools: **magnet** (new points stick to a candle's open, high, low or close), **stay in drawing mode** (the pin: the tool stays picked so you can draw several; Escape stops), **lock**, hide drawings, **undo** and **redo** (also Ctrl+Z and Ctrl+Shift+Z, or Cmd on a Mac, after clicking the chart), remove all. Drawings are kept in this browser for each symbol and timeframe. On a phone the tool rail is one row; swipe it sideways for more tools.
5. **Bar replay**: step through history bar by bar to see how a setup unfolds, without seeing the future.
6. **Import CSV bars for this series** (owner): adds your own bars to the selected series.

---

## 6. Strategies: build a rule set

A strategy is a set of rules saved as **versions**. A saved version never changes; editing and saving makes v2, v3, … Backtests and deployments always point to one exact version, so a result can be repeated.

### 6.1 Create

**The quick way: the guided builder.** Strategies opens on it. Answer four steps and give it a name:

1. **What to trade:** stock or index, futures, buy an option, option premium breakout, or option spread. The Forex side skips this step: it only builds Forex strategies.
2. **When to enter:** a ready idea (EMA cross, RSI, MACD, VWAP, or a fixed time each day). For a premium breakout: the reference time, the rise, the strike and the expiry.
3. **Times:** bar size, entry times and the time everything is closed. Forex: the market sessions.
4. **Risk:** trade size, stop and target. For F&O the size starts as a percent of capital, rounded down to whole lots.

Each side lists its own strategies: an option strategy never shows under Forex. One whose rules fit both shows on the side where you have run it, or on both until you run it.

The builder says the strategy back to you in words. **Create and save** makes the strategy and version 1; then click **Backtest this version**. **Open in the form first** lets you change any part before saving.

**The full way: the form.**

1. Open **Strategies**.
2. Type a name and click **Create strategy**. The editor starts **blank**: no indicators, one entry rule and one exit rule to fill in. You can also pick **Blank strategy** or a template under *New from template*, or **Import** one (docs/26).
3. Clicking a strategy in the list opens its latest saved version.
4. Edit in **Form** (easiest), **JSON** or **Graph**. Problems show next to the field and in the **Validation** list.
5. Click **Save version**.

### 6.2 The form, section by section

| Section | What you do |
|---|---|
| **Basics** | Name · Timeframe · Entry session start / end (HH:MM IST; empty for all day, as a new Forex strategy starts) · Exit all positions at (optional, e.g. 15:15). Forex sessions show on the Forex side only; options and partial exits on the India side only. |
| **Indicators** | Empty at first. Click **+ EMA**, **+ SMA**, **+ RSI**, **+ ATR**, **+ MACD** or **+ VWAP** only when a rule needs it, then set its period. **Remove** is greyed while a rule (or an ATR stop) uses it, and says which one. |
| **Entry rules (long)** | Match **All of these** or **Any of these**. Each rule reads like a sentence: **When** [price or indicator] **Condition** [is above, is below, crosses above, crosses below, …] **Compared to** [price, indicator or *A number...*]. Nothing is typed by hand except numbers. **Add group** puts rules in a group of their own, so you can say "A, and any of B or C". **Add order-flow rule** (Forex side) adds a rule on delta, walls, the order book, VWAP and more; such a strategy is checked in `OrderFlow › Strategy check` only. |
| **Exit rules (long)** | Same. |
| **Also trade short** | One switch (futures, options, intraday equity). Short rules start as the mirror of the long rules (above becomes below); edit them after. |
| **Trade options** | Folded away. Open it for a single option (CE/PE, ATM±n, expiry) or a spread preset. |
| **Risk** | Position sizing · Stop loss · Profit target. **More risk settings** (folded): trailing stop, partial exits, max risk per trade, max daily loss. |

**Position sizing**

| Method | Sizing value means |
|---|---|
| Fixed quantity | A fixed quantity. For F&O it must be a whole number of lots (65 for one lot of 65), or every trade is skipped. Lot sizes change: check them in Markets › Underlyings, or use percent of capital, which is rounded down to whole lots. |
| % of capital | Percent of cash put into each trade. |
| Amount at risk per trade | Amount you accept to lose if the stop is hit; quantity is worked out from the stop distance. |

The **Lots** field on the backtest form overrides sizing with a fixed number of lots.

**Stop loss / Target methods:** Percent, Points, ATR multiple (greyed until you add an ATR indicator), and for target also *Multiple of the stop (R)*.

**Partial exits** (backtest only): 1–3 steps, each closing a percent of the original quantity at a level, with an option to move the stop to entry after the first step. Details: docs/28 §2.

### 6.3 Example: EMA cross on NIFTY futures

- Timeframe 15m · session 09:15–15:00 · exit all at 15:15.
- Indicators: click + EMA twice and set the periods to 9 and 21; click + RSI (14).
- Entry rules, All of these: When EMA 9 · crosses above · EMA 21; When RSI 14 · is above · A number 50.
- Exit rules, Any of these: When EMA 9 · crosses below · EMA 21.
- Tick **Also trade short**: the short rules fill in as the mirror (crosses below, RSI below 50).
- Risk: Fixed quantity one lot · stop Percent 0.5 · target Multiple of the stop 2.

---

## 7. Backtest F&O step by step

### 7.1 The backtest form (`Backtests`, **Run** tab)

| Field | What to enter |
|---|---|
| **Strategy** (top) and **Strategy version** | The strategy and the saved version to test. |
| **Instrument** | Segment filter (All segments, Indices, Equity, Futures, Options) + search. Pick a future, an option, or an index (for an option strategy). |
| **Contract mode** | `specific`: trade exactly the contract you picked. `continuous`: a rolling futures series (see 7.2). |
| **Lots** | Optional. Fixed number of lots for every trade; overrides the strategy's sizing. |
| **From date / To date** | IST dates of the range. |
| **Initial capital** | Starting cash in ₹. |
| **Slippage bps** | Extra cost per fill in basis points (1 bp = 0.01 %). 2–5 is a fair start for liquid index F&O. |

Click **Run backtest**. The cost model is chosen for you: `in_fno_v1` for futures, options and continuous runs; `in_equity_intraday_v1` for equity.

### 7.2 Futures

**One contract (`specific`)**

1. Instrument: Futures filter → search `NIFTY` → pick a contract (e.g. the December future).
2. Contract mode: `specific`.
3. Dates inside that contract's life. The run force-exits on expiry day's last bar (reason `EXPIRY`).

**A rolling series (`continuous`)**

1. Instrument: the NIFTY future (any month).
2. Contract mode: `continuous`.
3. Pick a range across several expiries.

What happens:
- The app rolls **2 trading days before expiry** at the 09:15 IST open: the old contract is closed and the next opened, both legs costed, shown as a `ROLLOVER` row. The number of lots is kept; the new contract's lot size is used.
- Indicators are worked out on a back-adjusted series so a roll does not create a fake jump. **Fills are always at the real contract's price.**
- No new entries the day before expiry.
- Partial exits and multi-leg options are refused in continuous mode.

**Shorts:** add Short entry / Short exit rules. Stops and targets are mirrored for shorts. If a bar touches both stop and target, the stop wins.

**Margin:** a future blocks margin at entry (model `in_fno_margin_v1`: notional × a percent per underlying) and releases it at exit. If free cash is below the margin, the entry is skipped (`MARGIN`) and listed under skipped signals. This margin is an approximation, not the broker's SPAN number.

### 7.3 Options, one leg

In the strategy, **Trade options (add selector)**:

| Field | Values |
|---|---|
| Right | `CE` or `PE` |
| Moneyness | `ATM`, `ATM+1`, `ATM-2`, … (steps of the underlying's strike step) |
| Expiry | `CURRENT_WEEK`, `NEXT_WEEK`, `CURRENT_MONTH` |

Then on the backtest form pick the **index** (e.g. NIFTY 50) as the Instrument and contract mode `specific`. Your rules run on the index; the trade is in the option.

- ATM is picked from the index close of the **signal bar** (no look-ahead). The fill is at the next bar's open.
- Option stops and targets: `percent` or `rr` of the premium.
- Expiry: in-the-money settles at intrinsic value, out-of-the-money at 0.
- A long option blocks only its premium; a short option blocks premium + a percent of the underlying value.

**Premium source.** The result says which was used:
- **REAL**: stored real option candles cover the range.
- **Model**: Black-Scholes prices from the index, with the reason shown. Implied volatility and rates are model inputs, so treat these results as rough.

### 7.4 Multi-leg options (spreads)

In the strategy, **Spreads (backtest only, DSL 1.5)**: pick a preset or build 2–4 legs.

| Preset | Legs |
|---|---|
| Vertical spread | BUY CE ATM, SELL CE ATM+2 |
| Straddle | BUY CE ATM, BUY PE ATM |
| Strangle | CE ATM+n, PE ATM-n |
| Iron condor | SELL CE ATM+1, BUY CE ATM+3, SELL PE ATM-1, BUY PE ATM-3 |

Each leg has Action (BUY/SELL), Right, Moneyness, Expiry and Ratio (1–10). All legs must share one expiry.

Rules to know:
- Run on the index, contract mode `specific`, an intraday timeframe.
- Stop and target must be `percent` or `points` of the **net premium** (debit paid or credit received). A percent stop can go above 100 on a credit.
- All legs enter together at the next open and exit together. No legging, no adjustments, no trailing stop, no partial exits.
- **Margin is conservative**: each short leg blocks full short-option margin with no hedge benefit, so a spread needs far more cash in the backtest than at a real broker. The result says so.
- Multi-leg strategies are backtest only; they cannot be deployed to paper.

Worked examples with exact numbers: docs/28 §3.6.

### 7.5 Premium breakout: buy the call or put that rises first

Example: note the next-week ATM call and put at 09:45; buy the first one whose premium rises 10 points.

1. Strategies › **Guided builder** › **Option premium breakout** (or the *Premium breakout* template). Set the reference time, the rise (points or percent), the strike and the expiry, then **Create and save**.
2. **Backtest this version**. Instrument: the **index** (NIFTY 50), not a contract. Contract mode `specific`.
3. The result has a table **Premium breakout by day**: the strike, both premiums at the reference time, which side was bought and when.

- The rise is checked when a bar **closes**, and the option is bought at the next bar's open. Use a small bar size (1m or 5m) to react sooner.
- One trade a day. The stop and target are a percent of the premium.
- Backtest only: it cannot be deployed to paper yet.
- This rule depends on the option's own price, so trust it only when the premium source says **REAL**. With model prices it shows how the rule behaves, not what it would have earned.

### 7.6 Checklist before you trust a result

- [ ] The data label is what you expected (REAL or SYNTHETIC).
- [ ] Premium source is REAL, or you accept the model's rough prices.
- [ ] Lot size matches the contract's (shown in Markets › Underlyings).
- [ ] Cost model rates: badge shows **reviewed** or **rates to review** (Settings › Charges and margin).
- [ ] Skipped signals make sense (margin, expiry window, missing candles).
- [ ] **Re-run and compare** gives **identical result hash**.
- [ ] Tested on a second period you did not tune on (use Sweep's checking part, §9).

---

## 8. Read the backtest result

**Labels row:** data source (REAL/SYNTHETIC), cost model and rate set, premium source, multi-leg notes.

| Card | Meaning |
|---|---|
| Net P&L | Realised profit after all costs |
| Final equity | Cash + open positions at the last price |
| Win rate | Winning trade rows ÷ all trade rows |
| Max drawdown | Largest fall from a peak of equity |
| Trades | Trade rows (partial exits count as rows), plus signals skipped |
| Costs | All charges, both sides, all trades |

Below the cards:
- **Equity curve.**
- **Itemized costs**: brokerage, STT, exchange charges, SEBI fee, stamp duty, GST.
- **Exits by reason**: target, stop, trailing stop, time exit, `EXPIRY`, `ROLLOVER`, partial exit 1–3.
- **Skipped steps**: every signal not taken and why.
- **Trade list**: side, qty, entry/exit time and price, reason, gross, costs, net, margin. Multi-leg rows list each leg.

Buttons:
- **Re-run and compare**: same inputs must give the same result hash.
- **Deploy to paper**: opens a new paper deployment with this version and instrument.

Formulas for every metric: docs/18.

---

## 9. Sweep and Compare

**Sweep** (`Backtests`, **Sweep** tab) runs the same strategy many times with different values.

1. Market: Indian instrument (or Forex pair).
2. Strategy version, Instrument, Contract mode, Lots, dates, capital, slippage as in §7.
3. **Values to sweep**: choose a value (e.g. `ema9` period, stop %), then **Try these values** (`5, 9, 13`) or **From / To / Step**.
4. **Checking part**: tick **Hold out for checking** and set **Hold out the last N %** (or **Checking part starts**), then **Rank by** a metric. Combinations are ranked on the first part only and then shown on the held-out part. A value that only works on the first part is probably over-fitted.

**Compare** (`Backtests`, **Compare** tab) puts saved runs side by side: metrics, equity curves, costs.

---

## 10. Paper trading (Automation)

`Automation › Deployments`

1. **Create account**: name and capital (paper money).
2. **New deployment**:
   - *What to run*: Account · Strategy version (backtest-only versions are greyed) · Instrument · **Signals come from**: Strategy rules or Outside signals (Telegram).
   - *How it runs*: **Deployment mode** Paper or Live paper (owner only) · Contract mode · Lots · Start date (09:15 IST) · Slippage.
   - Check the summary, then create.
3. The page shows Cash, Equity, Day P&L, Open positions, the risk limits in use, and each deployment's orders, executions and events.

| Mode | Prices |
|---|---|
| Paper | Replays stored bars from the start date |
| Live paper | Live Flattrade prices; fills are simulated, **no order reaches the broker** |

Risk checks before every paper order: kill switch, lot multiple, margin, entry window before expiry, max risk per trade, max daily loss, account limits (Settings › Risk limits). The risk engine always wins.

**Telegram signals** (`Automation › Signals`): read trade calls from a Telegram channel and run them as paper trades. Messages are treated as untrusted text. See docs/27.

**Telegram signals for Forex (MT5 demo).** A channel can also ask an MT5 demo bot to enter or exit:

1. On the server set `MT5_SIGNALS_ENABLED=true` (with `MT5_ORDERS_ENABLED`, `MT5_BOTS_ENABLED` and `TELEGRAM_READER_ENABLED`) and restart the backend.
2. Build a strategy that holds the stop loss and target you want (its entry rules are not used).
3. Forex › Automation › New bot: choose it, the symbol (for example XAUUSD) and a short timeframe, and set **Entries come from** to *Outside signals (Telegram)*. Leave the mode on Approval at first.
4. Settings › Connections › Telegram › Link a chat: choose the chat, set **Send signals to** to the bot, and write the words that mean buy, sell and exit. Switch the link on.
5. Start the bot. A matching message is acted on when its bar closes; the bot's Signals tab shows each one and why it was or was not taken.

The message gives the direction only. The lots, stop loss, target and limits are the bot's own. See docs/29 section 17.

---

## 11. Activity: journal and daily summary

- **Journal**: every paper trade, with notes you can add.
- **Daily summary**: the day's P&L, trades, costs and risk events, in IST.
- **Tools › Charges**: work out brokerage, STT, exchange fees, SEBI fee, stamp duty and GST for any trade before you place it.

---

## 12. Forex and MT5

Switch the header to **Forex**.

| Menu | What it is for |
|---|---|
| Home | MT5 demo balance, equity, open positions, bots |
| Markets | Broker symbols from the MT5 terminal |
| Chart | Forex candles |
| Strategies | Same studio; Forex sessions can be set |
| Backtests | **Forex** (simulated bid/ask spread, pip and lot math, leverage) and **Trendline Breaker** report |
| Automation | Bots that run on the MT5 demo account |
| Activity | Orders log, Deals, Bot results |
| Tools | Pip, lot and margin calculators |

The MT5 link is an Expert Advisor in your MT5 terminal that talks to the app. Setup steps: docs/29 and **Settings › Connections › MT5**. Only **demo** accounts are accepted; orders and bots stay switched off until you turn them on.

---

## 13. Settings

Each market has its own Settings: **India settings** shows only Indian parts, **Forex settings** shows only Forex parts. Switching the market at the top switches the Settings too.

| Page | India | Forex | What it holds |
|---|---|---|---|
| Connections › Brokers | yes | – | Flattrade: broker keys (encrypted), daily login, live feed, contract files. Upstox: the token for the Indian OrderFlow |
| Connections › Telegram | yes | yes | Bot token and channels for signals and alerts |
| Connections › MT5 | – | yes | Bridge pairing and status |
| Connections › AI | yes | yes | AI provider key for drafting strategies (AI never bypasses risk) |
| Risk limits | paper accounts | MT5 connections | India: Max order qty, Max notional, Max open positions, Max loss per trade, Max daily loss. Forex: lots per order, open positions, total lots, daily loss |
| Charges and margin | yes | – | Indian cost and margin rates in use and their review status |
| Alerts and reminders | yes | yes | Alert channel test; India also holds the NSE market calendar |
| Users | yes | yes | Users and roles (owner only) |
| Account | yes | yes | Profile and change password |

---

## 14. Rules the app always follows

- Money is exact (no rounding drift); times are stored in UTC and shown in IST.
- A saved strategy version never changes.
- No look-ahead: a decision uses only bars up to the signal bar; fills come at the next bar's open.
- The risk engine decides; nothing (AI included) can skip it.
- Paper and live data are never mixed; REAL and SYNTHETIC data are never mixed.
- The same inputs always give the same result hash.

---

## 15. Common problems

| You see | Why | Do this |
|---|---|---|
| "Save a strategy version first" | No saved version | Strategies › Validate › Save version |
| Run shows SYNTHETIC | The stored bars for that series are sample bars | Delete the sample bars and load real ones, or import a CSV |
| 0 trades | See **Why there are no trades** under the result; often the capital or quantity is too small for one lot | Raise Initial capital, or set the quantity to whole lots |
| "no real premiums" / "no lot size effective on" | Contract files imported, but no real bars or older lot history | Log in to Flattrade and load history for that range |
| Many skipped signals with `MARGIN` | Capital too small for the contract's margin | Raise Initial capital or lower Lots |
| Quantity rejected (`LOT_SIZE`) | Sizing is not a whole number of lots | Use a multiple of the lot size or the Lots field |
| No entries near expiry | Entries are blocked the day before expiry | Expected |
| Option run says premium source "model" | No stored real option candles for the range | Accept rough prices, or capture real data first |
| Multi-leg refused | Continuous mode, daily timeframe, or mixed expiries | Use `specific`, an intraday timeframe, one expiry |
| Live chain / live paper empty | Not logged in to Flattrade today, or market closed | Settings › Connections › Brokers › log in |
| Deployment refused "backtest only" | Version uses partial exits or multi-leg | Deploy a version without them |

---

More detail: F&O rules docs/19 · partial exits and spreads docs/28 · backtest and paper engine docs/07 · live paper docs/20 · metrics docs/18 · Forex docs/17 and docs/29.
