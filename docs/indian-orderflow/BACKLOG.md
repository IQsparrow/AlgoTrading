# Indian OrderFlow — tasks and risks

Status: TODO, IN_PROGRESS, BLOCKED, IN_REVIEW, TESTING, COMPLETED. A task is COMPLETED only when its tests ran and the result is written in `PROGRESS.md`.

Owners are this project's agents (`docs/21_DEV_OPERATING_MODEL.md`): planner, data-dev, backend-dev, frontend-dev, qa-reviewer, docs-keeper, and the Owner. The ten roles in the request map onto them; one agent owns a task and two never write the same file at once.

| ID | Phase | Task | Owner | Needs | Status | Done when |
|---|---|---|---|---|---|---|
| IOF-001 | 0 | Repository audit | planner | – | COMPLETED | `00-repository-audit.md` |
| IOF-002 | 0 | Architecture | planner | 001 | COMPLETED | Owner said "Start Phase 1" on 2026-12-25 |
| IOF-003 | 1 | Provider contract and capabilities, for free and paid feeds (`03-market-data-contract.md`) | backend-dev | 002 | COMPLETED | One shared set of contract tests; simulated providers of every shape in section 7 pass it |
| IOF-004 | 1 | Upstox connection: plug-in, token check, feed address | data-dev | 002, Owner's token | BLOCKED | Built and in the app: Settings › Connections › Brokers. No secret in answers, errors or logs (tests). Waits for: the owner's token |
| IOF-005 | 1 | Contract list: current futures, ATM strikes, rollover; our own contract id with a key per provider | data-dev | 003 | COMPLETED | Tests, and today's contracts found from Upstox's real file |
| IOF-006 | 1 | WebSocket: connect, subscribe, reconnect, restore | data-dev | 004 | TESTING | Mock and local-server tests pass: drop, 401, 429, silence, market closed. Waits for a real session |
| IOF-007 | 1 | Message decoder | data-dev | 003 | TESTING | Bytes from Google's library decode to the expected values. Waits for real messages |
| IOF-008 | 1 | Normalised events and quality labels | backend-dev | 007 | COMPLETED | Off-grid price refused; labels as in architecture 5 |
| IOF-009 | 1 | Feed health route and tab | backend-dev, frontend-dev | 006 | COMPLETED | Tests, and walked with the simulated market at 1440 and 390 px, dark and light. Real values follow with IOF-006 |
| IOF-022 | 1, 7 | Feed capability check | data-dev | 006 | BLOCKED | Counting is built. Waits for a real session, then fills `09-feed-capability-validation.md` |
| IOF-010 | 2 | Book for any depth, in both modes (picture, changes), and its figures | backend-dev | 008 | COMPLETED | Built early: the feed health needs it. Known answers at 5, 30 and 200 levels; a missing number drops the book |
| IOF-011 | 2 | DOM route and socket channel | backend-dev | 010 | COMPLETED | Known answers at 5 and 200 levels, holes, an empty side, stale, broken and closed; owners only (`13-api-contract.md`) |
| IOF-012 | 2 | DOM screen (India's own OrderFlow tabs: done with IOF-009) | frontend-dev | 011 | COMPLETED | Walked at 1440 px with 5 and with 200 levels, at 390 px with 5, dark and light; no order button |
| IOF-034 | 2 | The owner's own watch list on the screen (which underlyings, how many strikes, next month) | backend-dev, frontend-dev | 009 | COMPLETED | Any of the 228 F&O names, NSE and BSE; stored for each owner; a running feed follows a saved list; walked at 1440 and 390 px |
| IOF-014 | 3 | Storage design from measured rates | backend-dev | 022 | TODO | `14-database-design.md` with measured sizes |
| IOF-013 | 3 | Recording, sessions, clean-up, recovery | backend-dev | 014 | TODO | A killed server loses at most the last seconds and says so |
| IOF-015 | 4 | Heatmap columns | backend-dev | 013 | IN_REVIEW | Built live from memory, before 013, at the owner's request. Equals the books fed in, cell by cell. Left: past days from recordings, and the same test against them |
| IOF-016 | 4 | Heatmap screen | frontend-dev | 015 | COMPLETED | Unknown area drawn as unknown; walked at 1440 and 390 px, 5 and 200 levels |
| IOF-017 | 5 | Wall detection and life | backend-dev | 013 | TODO | Same input gives the same walls; no reason claimed |
| IOF-018 | 5 | Imbalance history | backend-dev | 010 | TODO | – |
| IOF-019 | 5 | Alerts through the existing service | backend-dev | 017 | TODO | Cooldown, off by default |
| IOF-020 | 6 | Volume profile (estimated) | backend-dev | 013 | TODO | Sums equal the day's candle volume |
| IOF-021 | 6 | VWAP, gaps, session levels | backend-dev | – | TODO | Documented formulas with known answers |
| IOF-023 | 7 | Footprint | backend-dev | 022 | TODO | Built only if 022 allows; otherwise the screen says why not |
| IOF-024 | 7 | Delta and CVD | backend-dev | 022 | TODO | As 023 |
| IOF-025 | 8 | Replay | backend-dev, frontend-dev | 013 | TODO | Replay equals live, byte for byte |
| IOF-026 | 9 | Rule conditions | backend-dev | 017, 020, gold OF-1001 | TODO | No look-ahead test; stale data gives no signal |
| IOF-027 | 9 | Paper trading | backend-dev | 026 | TODO | Risk check has the last word; fill assumptions written down |
| IOF-028 | 10 | AI assistant | backend-dev | 017 | TODO | An invented number is refused |
| IOF-029 | 11 | Monitoring and alerts for the feed | backend-dev | 009 | TODO | – |
| IOF-030 | 11 | Security review | qa-reviewer | all | TODO | – |
| IOF-031 | 11 | Performance tests | qa-reviewer | all | TODO | Measured, on the Mac and the VPS |
| IOF-032 | 11 | Deployment and rollback on the VPS | Owner, docs-keeper | all | TODO | – |
| IOF-033 | all | Documents | docs-keeper | – | IN_PROGRESS | Each phase updates its pages |

## Risks

| # | Risk | Effect | What we do |
|---|---|---|---|
| R1 | The analytics token does not open the WebSocket | A login every morning | Test first in phase 1; fall back to Upstox's own login page |
| R2 | The update rate is unknown | Storage and processor cannot be sized | Measure 30 minutes before designing storage |
| R3 | The feed shows only some trades | No footprint, delta or CVD, not even estimated | Decide from measurement; screens say why |
| R4 | Five levels only | Thin heatmap, weak wall detection | Say so on screen; a Plus or Dhan provider is a later choice with a monthly cost |
| R5 | No sequence numbers | A quiet loss cannot be seen | Mark reconnects and silences; compare day volume with the candle each day |
| R6 | Data may be shown to the account holder only | A `member` must not see it | Owner-only routes, tested |
| R7 | Pages and `.proto` disagree on the mode name | First subscription may be refused | Read the server's answer; one small change |
| R8 | Two sessions write the same files (gold phases 10 to 13) | Lost or mixed changes | Indian code starts after gold is finished |
| R9 | Disk: 22 GB free on the Mac; the VPS is not measured | Recording stops | Keep times, disk guard, measure first |
| R10 | The VPS runs natively on Windows | A package may behave differently | No new package is used; the owner checks on the VPS |
| R11 | Upstox changes rules (masking from 11 January 2027, static IP) | The connection breaks | Read the announcements page at the start of every phase |
| R12 | Two Indian depth screens (Flattrade and this) | Confusion | One links to the other; decided in phase 2 |
| R13 | Contract change at expiry, ATM moves in the day | Holes in a recording | The recording is per contract; a change is an event with its time |
| R14 | One process, more feeds | Slow answers | Measure; split out as the gold architecture says |
| R15 | The owner has no Upstox API app yet | Phase 1 cannot be checked live | Owner's step, `02-upstox-integration.md` section 7 |
| R17 | A paid feed has a shape the design did not expect | Rework when paying | Every shape in `03-market-data-contract.md` section 2 is built and tested with simulated providers first; a new vendor's documentation is read against that list before buying |
| R18 | Paying for more depth is taken to mean real trades | Money spent, footprint still estimated | Stated on the contract page: Upstox Plus adds depth, not the side of trades |
| R16 | Market closed (25 December is a holiday, then the weekend) | No live check before Monday 28 December, 09:15 IST | Build against recorded and mock messages first |
