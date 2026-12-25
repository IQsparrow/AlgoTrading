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
- **Kill switch** stops every new paper order at once. It is checked before every order.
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
| Contract list (all F&O underlyings, expiries, strikes, lot sizes) | Flattrade's public contract files, imported daily at 08:30 IST. **Settings › Connections › Flattrade › Contract files › Refresh now** imports them on demand. |
| Live prices | The Flattrade feed, after you log in to Flattrade that day. Ticks become 1-minute bars marked REAL. |
| Older history | Fetched from the broker when you are logged in. *Status: the broker's history calls failed in the 10–11 Dec 2026 checks, so history depth is not confirmed yet (docs/20 §15).* |
| Your own files | **Chart › Import CSV bars for this series** (owner only). |
| Sample names | NIFTY, BANKNIFTY and three stocks have a labelled **SYNTHETIC** sample so you can try every feature offline. |

**What this means for F&O backtests today:** a backtest on REAL data needs real bars stored for the range you pick (from the live feed or a CSV import). Without them, use a sample name; the result is labelled SYNTHETIC.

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
  5. **Stop recording** keeps what was stored.

**Underlyings** (`Markets › Underlyings`): every F&O name from the contract files, with today's lot size, lot size per expiry, expiries and strike step. "Not tradable" marks names such as INDIA VIX.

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
4. Draw lines with the drawing toolbar.
5. **Bar replay**: step through history bar by bar to see how a setup unfolds, without seeing the future.
6. **Import CSV bars for this series** (owner): adds your own bars to the selected series.

---

## 6. Strategies: build a rule set

A strategy is a set of rules saved as **versions**. A saved version never changes; editing and saving makes v2, v3, … Backtests and deployments always point to one exact version, so a result can be repeated.

### 6.1 Create

1. Open **Strategies**.
2. Type a name and click **Create strategy**. The editor starts **blank**: no indicators, one entry rule and one exit rule to fill in. You can also pick **Blank strategy** or a template under *New from template*, or **Import** one (docs/26).
3. Clicking a strategy in the list opens its latest saved version.
4. Edit in **Form** (easiest), **JSON** or **Graph**. Problems show next to the field and in the **Validation** list.
5. Click **Save version**.

### 6.2 The form, section by section

| Section | What you do |
|---|---|
| **Basics** | Name · Timeframe · Entry session start / end (HH:MM IST) · Exit all positions at (optional, e.g. 15:15). Forex sessions are folded away; Forex pairs only. |
| **Indicators** | Empty at first. Click **+ EMA**, **+ SMA**, **+ RSI**, **+ ATR**, **+ MACD** or **+ VWAP** only when a rule needs it, then set its period. **Remove** is greyed while a rule (or an ATR stop) uses it, and says which one. |
| **Entry rules (long)** | Match **All of these** or **Any of these**. Each rule reads like a sentence: **When** [price or indicator] **Condition** [is above, is below, crosses above, crosses below, …] **Compared to** [price, indicator or *A number...*]. Nothing is typed by hand except numbers. |
| **Exit rules (long)** | Same. |
| **Also trade short** | One switch (futures, options, intraday equity). Short rules start as the mirror of the long rules (above becomes below); edit them after. |
| **Trade options** | Folded away. Open it for a single option (CE/PE, ATM±n, expiry) or a spread preset. |
| **Risk** | Position sizing · Stop loss · Profit target. **More risk settings** (folded): trailing stop, partial exits, max risk per trade, max daily loss. |

**Position sizing**

| Method | Sizing value means |
|---|---|
| Fixed quantity | A fixed quantity. For F&O it must be a whole number of lots (e.g. 75 for one lot of 75). |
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

### 7.5 Checklist before you trust a result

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
| Connections › Flattrade | yes | – | Broker keys (encrypted), daily login, live feed, contract files |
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
| Run shows SYNTHETIC | No real bars stored for that range | Pick a range with stored real bars, or import a CSV |
| Many skipped signals with `MARGIN` | Capital too small for the contract's margin | Raise Initial capital or lower Lots |
| Quantity rejected (`LOT_SIZE`) | Sizing is not a whole number of lots | Use a multiple of the lot size or the Lots field |
| No entries near expiry | Entries are blocked the day before expiry | Expected |
| Option run says premium source "model" | No stored real option candles for the range | Accept rough prices, or capture real data first |
| Multi-leg refused | Continuous mode, daily timeframe, or mixed expiries | Use `specific`, an intraday timeframe, one expiry |
| Live chain / live paper empty | Not logged in to Flattrade today, or market closed | Settings › Connections › Flattrade › log in |
| Deployment refused "backtest only" | Version uses partial exits or multi-leg | Deploy a version without them |

---

More detail: F&O rules docs/19 · partial exits and spreads docs/28 · backtest and paper engine docs/07 · live paper docs/20 · metrics docs/18 · Forex docs/17 and docs/29.
