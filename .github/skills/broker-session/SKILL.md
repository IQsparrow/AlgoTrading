---
name: broker-session
description: Rules for work that needs the owner's real Flattrade session - live quotes, option chain, history bars, login reminder. Data only.
---
# Broker session (Flattrade, data only)

Source of truth: `docs/20_LIVE_PAPER_PLAN.md`, `docs/19_PHASE1B_FNO_PLAN.md` section 6, `docs/24_ADDING_A_BROKER.md`.

1. **Data only.** No order, modify or cancel call to the Indian broker exists in this project (D75). Do not add one. Trading on the Indian side is paper only.
2. `LIVE_RUNNER_ENABLED` stays false unless the owner says otherwise in the task. `LIVE_FEED_ENABLED` starts the data feed only.
3. **The owner logs in** on the Connections screen each day. The session ends daily. Never automate the login or store the password, the one-time code or its seed.
4. The key works only from the IP address registered at the broker and with the registered redirect address. If a call is refused for either, report it; do not try other addresses.
5. **Not connected is a normal state.** Everything that needs a session waits and shows "not connected, log in", then resumes after login without a restart. Nothing falls back to sample prices and nothing fails with a 500.
6. **One source per series.** Broker bars and quotes never mix with sample or other-source data; a real-data run is refused rather than filled with a placeholder.
7. Any instrument is addressed by its token and exchange from the instruments table. No hard-coded token, symbol list, lot size or expiry rule.
8. Respect the measured limits (subscriptions, calls per second, history depth) recorded in docs/20; ask for only the ranges that are missing; closed bars only.
9. A quote with no value shows empty, never zero and never a model price presented as a quote. Each quote carries its time and a stale flag.
10. Tests use the fake client. A market-hours walk follows `demo-walk`; outside market hours the walk is listed as "Not verified".
