---
name: demo-walk
description: How to run a walk on the real MT5 demo account or a real broker data session, and how to report it. Use whenever a task says "walk on the demo account" or "walk on the real session".
---
# Demo walk

A walk proves the feature on the real terminal or session. Tests passing is not a walk.

Before
1. Full test suites green first. Never walk on a red build.
2. Confirm the account is the demo account and the bridge reports the version you just built.
3. Turn switches on **only for the walk**, as environment variables of the backend process you start, not in `.env`. Say in the report which switches were on and for how long.

During
4. Smallest size the symbol allows (0.01 lots unless the task says otherwise).
5. Every order goes through the app's own routes or screens. Never insert a row into the database to make something happen; if a case can only be reached that way, say so and mark it "forced".
6. Record numbers as you go: times from click (or bar close) to result, prices, tickets, each refusal with its check name.
7. Never close a position, cancel an order or stop a process the walk did not create.
8. If something looks wrong, stop the walk, turn the switches off, then investigate.

After
9. Close what the walk opened. Stop the bots it started.
10. Turn every switch off (server switches and `InpAllowTrading`), restart the backend without them, and **prove it**: place one order and show it is refused with `server_switch`.
11. Compare results with the terminal: balance change against the sum of stored deals, and the History tab row by row when it can be read. Say which comparison you could not do.
12. Remove any sign-in you placed in a browser. Delete scratch files that hold tickets or account numbers.

Report: a table of steps with result and time; every refusal seen; bugs the walk found and their fix commits; a "Not verified" list naming each case that ran only in tests.

Market-hours walks (NSE 09:15 to 15:30 IST, trading days): if the market is closed, build and test everything else, skip the walk, and list it under "Not verified". Do not fake it with stale prices.
