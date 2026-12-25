## 12. Strategy compatibility

No strategy declares what it needs. Refusals are hard-coded in about six places with separate copies.

**Practical model, no database or document change**

```python
requirements(dsl)   # derived: data (ohlcv | orderflow | premiums)
                    # features (shorts, options, legs, partial exits,
                    # trailing, fx sessions, vwap, signal model)
ENGINE_SUPPORTS = {"india_backtest": {...}, "fx_backtest": {...},
                   "paper": {...}, "mt5_bot": {...}, "orderflow": {...}}
check(dsl, engine)  # one function, same error codes as today
```

The screen can then disable impossible actions before you press them. Migrate one engine at a time, comparing with current refusals.
