## 24. Recommended first task: T-01, "Stop means stop"

**Why:** it removes real risk, is small, rewrites nothing, and creates the single halt rule later work builds on.

**Scope**
1. One function answers "are new entries blocked?" for every India path, including the manual step.
2. MT5 Stop, Pause, kill switch and Close all also queue a cancel for each resting order the app owns.
3. A killed bot no longer moves its existing limit orders.
4. The kill button says what it covers.

**Out of scope:** making the India switch stop MT5 (your decision), the Expert Advisor, anything real-money.

**Files:** `live/controls.py`, `paper/service.py`, `mt5/bots.py`, `mt5/risk.py`, `mt5/orders.py`, `mt5/engine.py`, `HeaderBar.tsx`, and their tests.

**Risks:** some of these files are in the uncommitted gold work, so commit first. Cancelling must never touch orders you placed yourself in the terminal.

**Check:** tests fail before and pass after; then one demo walk: place a resting order, stop the bot, confirm it is gone in the terminal.
