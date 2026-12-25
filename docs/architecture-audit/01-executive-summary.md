## 01. Executive summary

**Sparrow is a personal research, backtest and paper-trading platform for Indian markets, plus demo-account trading on MT5 and a new order-flow module.** It cannot place a real Indian order: no such code exists, and a test guards this.

**Verdict:** the foundation is sound. **Do not rewrite it, and do not move to microservices.** The complexity comes from parts repeated beside each other (trade loops, risk engines, order-flow screens) and from market rules scattered as string checks.

**Fix these first**

1. **192 files are uncommitted**, from three streams of work in one folder. One bad command loses all of it.
2. **MT5 resting limit/stop orders survive Stop, Pause and the kill switch** ✔
3. **The India global kill switch does not stop a manual paper step** ✔
4. **Generated prices can appear and keep moving on a real-named instrument** such as NIFTY 50 ✔
5. **The backup script would fail** with the app's own database address ✔

**Preserve:** Decimal money, UTC storage, the versioned strategy document, next-bar fills, the real/synthetic option guards, the MT5 demo checks, encrypted secrets and the large test suite.


## 02. Application overview

| Question | Answer |
|---|---|
| Who it is for | You, as owner; a "member" role exists |
| Problem it solves | Build a rule strategy, test it, run it on paper or an MT5 demo, and read market data |

**What you can do today**
- Chart India and Forex, with indicators, drawings and replay.
- Build strategies with forms; backtest, sweep and compare.
- Run India paper deployments; send signals by webhook or Telegram.
- With the MT5 bridge: place demo orders by hand and run demo bots.
- Watch live gold order flow; replay it; paper-test order-flow rules.

**Partial**
- Real Indian live data and history (not proven in market hours).
- Indian OrderFlow (simulated prices only).
- Partial exits and multi-leg options (backtest only).

**Not implemented:** real-money trading, crypto trading, commodities on MCX, news or sentiment, machine learning, deep learning, computer vision, code strategies, a drag-and-drop visual builder, screeners, a portfolio page, walk-forward testing.

