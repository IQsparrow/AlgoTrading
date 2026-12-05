---
name: mt5-bridge
description: Recipe for changing mt5/AlgoBridge.mq5 (the Expert Advisor), compiling it and loading the new build in the terminal.
---
# MT5 bridge (AlgoBridge.mq5)

1. Read `docs/29_MT5_BRIDGE.md` sections 2, 5 and the section for the step you are changing. The bridge talks only by outgoing `WebRequest`, token in the body.
2. **One `OrderSend`**, reached only through the carry-out function, after every bridge refusal (trading input off, not demo, expired, id already carried out, bridge limit, symbol not found). No async send, no trade class, no second call site.
3. Inputs the app cannot change stay inputs: `InpAllowTrading` (default false), `InpMaxLotsPerOrder`, `InpMaxOpenPositions`. Never change a default to a less safe value.
4. Never write the token to a file, a preset (`.set`), the journal or the chart text. Never copy a server error body into the chart text; show the status code and a fixed message.
5. Carried-out ids: write and flush the id before sending; if the write fails, refuse the order.
6. Bump `BRIDGE_VERSION` and the expected version in `backend/tests/test_mt5.py` and the fake bridge together. Mirror every bridge behaviour change in `backend/tests/mt5_fake_bridge.py`, because MQL5 has no unit tests.
7. Compile with MetaEditor from the command line (see `vps-windows`) until the log shows **0 errors, 0 warnings**. `*.ex5` is never committed.
8. Load the new build: copy `.mq5` and `.ex5` to the terminal's `MQL5\Experts`, then **close and restart the terminal**. Recompiling or re-applying inputs does not reload a running Expert Advisor. Confirm the version the app reports before any walk.
9. Report which bridge changes were exercised on the real terminal and which were only compiled.
