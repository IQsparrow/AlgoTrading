# 00 — Vision and Requirements (owner's words)

**This file is written by the owner. It outranks every other doc when they disagree.**
Fill in the blanks in plain words (Tamil or English). Short answers are fine. Claude turns this into specs and tasks.
Status: **DRAFT — sections marked ✍️ are waiting for the owner.**

## 1. What this product is for ✍️
- In one or two sentences, what should this app do for me?
  >
- My main goal (pick and rank): learn trading / test my own strategies / automated paper trading / automated real-money trading / signals and alerts / other
  >
- Who uses it: only me / me and friends / customers later
  >

## 2. My day with the app ✍️
Describe a normal trading day, step by step. Example: "Before 9:15 I open the app and see …; at 9:20 it …; at 15:30 I get …".
  >

## 3. Markets and instruments ✍️
- Must have now (for example NIFTY options, BANKNIFTY options, stock futures, equities):
  >
- Later:
  >
- Not needed:
  >
- Trading style: intraday / positional / option buying / option selling / spreads / other
  >

## 4. What feels wrong today ✍️
List what does not match what I imagined (features, screens, data, flow, speed, complexity).
  1.
  2.
  3.

## 5. Must-have features, in priority order ✍️
  1.
  2.
  3.
  4.
  5.

## 6. Change requests (add any time)
| Date | What I want changed or added | Why | Status |
|---|---|---|---|
| | | | |

## 7. Screens I expect ✍️
For each screen: what I want to see and do there. (Sketch or screenshot references are welcome in `mockups/`.)
  -

## 8. Money, risk and limits ✍️
- Paper capital to simulate:
- Max loss per day I accept:
- Max loss per trade:
- Max open positions:
- When do I want real-money trading (if ever), and with which broker:
  >

## 9. Alerts and reports ✍️
- Where do I want alerts (Telegram / email / in-app):
- What do I want to be told about:
- Daily / weekly report contents:
  >

## 10. Constraints ✍️
- Monthly budget (data, VPS, AI tools):
- Time I can give per day:
- Deadline or target date:
  >

## 11. What is already built (for comparison; kept by docs-keeper)
- Web app: TradingView-style chart, indicators, bar replay, Strategy Studio (JSON DSL), backtests with Indian costs, paper accounts with ledger and reconciliation, risk limits and kill switch.
- F&O: futures (continuous, rollover, expiry), options (chain, ATM selection, Greeks, IV), margin and F&O costs, daily positional backtests.
- Data: SYNTHETIC by default; importers for NSE bhavcopy and scrip master (not yet checked on real files).
- Live paper (Flattrade market data, no orders): feed, 1m bars, runner, safety halts, option chain screen, alerts (Telegram/email), daily summary. Built and tested on a fake feed; first real login pending.
- Not built: real-money orders, Forex, AI assistant, real option premiums in backtests, Dhan historical data.
