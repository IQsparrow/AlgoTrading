---
name: signal-model
description: Recipe for adding or changing a built-in signal model (such as Trendline Breaker) ported from an indicator, and wiring it to the chart overlay, the report and a bot.
---
# Built-in signal model

Pattern to follow: `backend/app/strategies/trendline_breaker.py`, `backend/app/mt5/tlb.py`, `tlb_bot.py`, `docs/29` section 14.

1. **Reference first.** Save the indicator's source under `docs/reference/` as text. If the source is missing, stop and ask; do not port from screenshots or a description.
2. **Pure model, no I/O.** Input: closed bars, tick size, validated parameters. Output: per-bar state and events. Decimal prices, UTC times, deterministic, with a result hash. No raw user code ever runs.
3. **Port the rules exactly**, including the order of steps inside a bar and tie rules of built-in functions (for example which bar wins when two highs are equal). Write each rule you could not confirm against the original platform into "Not verified".
4. **No look-ahead.** A value known N bars late is used N bars late. Test: changing bars after a decision bar never changes earlier output.
5. **Tests.** Hand-made bar sequences with the expected events written out from the source's rules, plus one real-bars fixture with pinned output. Say plainly that a pinned fixture only guards against change; it does not prove the port matches the original.
6. **Strategy integration.** A named model with validated parameters in a new rule-document version; old versions stay valid. Every engine that cannot run it refuses with a clear error.
7. **One implementation.** The chart overlay, the report and the bot all call the same model on the server. Nothing is re-implemented in the browser.
8. **Live differs from the indicator.** State what the indicator assumes that live trading cannot do (for example a fill at a price known only after the bar closes), offer the achievable entry modes, and show the results side by side with real spread and costs.
9. **Bot.** Through the MT5 order path only (`mt5-order-path`), approval mode by default.
10. Report the last ten model events with times and prices so the owner can compare with the original chart.
