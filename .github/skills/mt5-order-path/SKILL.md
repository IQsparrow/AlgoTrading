---
name: mt5-order-path
description: Rules for any change that can create, change or cancel an order on the MT5 bridge (manual orders, bots, signals, models). Use before touching backend/app/mt5/orders.py, risk.py, bots.py, engine.py or anything that calls them.
---
# MT5 order path

Source of truth: `docs/29_MT5_BRIDGE.md` sections 2, 12, 13 and 15. Read them first.

1. **Demo only, two checks.** The app queues nothing unless the account's `trade_mode` is `demo`; the bridge refuses unless `ACCOUNT_TRADE_MODE` is demo. No setting, route or test helper turns either off.
2. **Switches default off.** `MT5_ORDERS_ENABLED`, `MT5_BOTS_ENABLED`, `MT5_SIGNALS_ENABLED` (server) and `InpAllowTrading` (bridge). A new order source gets its own switch, default false, documented in `.env.example`.
3. **One path.** Every order goes through `orders.place` with every check in section 12. No second function, no direct insert into `mt5_orders`, no direct bridge call. The source says who asked: `manual`, `bot:<id>`, `signal:<id>`.
4. **Risk engine is authoritative.** AI text, a signal, a model or a bot never chooses past a limit, never raises one, never skips a check. Lot size comes from the deployment's sizing rule, never from a message or a model answer.
5. **Stops travel with the order.** An opening order carries its stop loss (and target when there is one). No stop where one is required means refused, never guessed.
6. **At most once, never late.** The app makes the id; status changes are conditional updates (`WHERE id AND status = expected`); an order is handed out once, expires 5 s after creation, is never resent; no result in 10 s is `unknown` and is settled from later check-ins.
7. **Closed bars only** for any decision; one decision per deployment and bar (unique key); a late bar or a gap does nothing.
8. **Ownership by tag.** A bot or signal deployment manages only positions carrying its own order tags, never "all positions on the symbol".
9. **Money** is Decimal in Python, strings in JSON, formatted with the symbol's digits in MQL5. Times UTC.
10. **Finished order rows are never edited.** New facts go in new rows or events.

Tests every change needs: both demo checks, each switch, the refusal you added (stored by name), at-most-once delivery, two requests racing a limit (Postgres-marked when it depends on row locks), another user's connection (404), no token in logs.

If the task asks for something that breaks a rule above, stop and report instead of building it.
