## 16. UI/UX audit

I opened 36 screens at desktop width and looked at a sample as images. I did not judge every screen visually.

| Page | Concern | Priority |
|---|---|---|
| Home | Clear; your database shows 7 accounts and 9 deployments of test data | Low |
| Watchlist | About **10 screens long**: search results sit under your list | High |
| Option chain | Many controls above the table | Medium |
| India chart | Dense; side rail stacks several tools; no order ticket | High |
| Forex chart | Empty until the bridge checks in; a second chart implementation for samples | High |
| Strategies | Shows "Type a number." errors before you type anything | High |
| Deployments | Accounts, deployments, orders and ledger on one page | High |
| Gold OrderFlow | **12 tabs** | Medium |
| India OrderFlow | Overlaps "Depth and flow" | High |
| Connections | Developer text: "set LIVE_FEED_ENABLED=true in .env" | Medium |
| Backtests | Long result page; three tabs not in the address | Medium |
| MT5 screens | Unknown account type shown as **DEMO** ✔; header and chart can show different accounts ✔ | **P0/P1** |
| Kill switch button | One label, two scopes | High |

| Question | Answer |
|---|---|
| India/Forex switching clear? | Yes |
| Account switching clear? | No: each screen picks its own |
| Trading terminal efficient? | MT5 yes; India has none |
| Strategy builder understandable? | Better than before; still three columns and nested tabs |

**Current:** Home · Markets · Chart · OrderFlow · Strategies · Backtests · Automation · Activity · Tools · Settings (ten items, up to three tab levels).

**Proposed**

```
Home
Trade        chart + watchlist + positions/ticket; order flow as a view
Markets      watchlist, option chain, heatmap
Strategies   build · test (run, sweep, compare, reports)
Automation   deployments and bots, signals (incl. Telegram), approvals
Activity     orders, deals, journal, daily summary
⚙            connections, risk, charges, alerts, calendar, AI, users, feed health
```

- **Keep:** Home, chart, option chain, Automation.
- **Merge:** Backtests into Strategies; Journal with Summary; Tools into the pages that use them.
- **Redesign:** Deployments, Forex symbols, watchlist, strategy screen.
- **Remove only after checks:** "Depth and flow" (India OrderFlow has no recorder yet), the graph tab and reactflow, the Forex sample chart (it is the no-bridge fallback).
- **Design system:** you have one (`components/ui`, neutral tokens, no blue). Finish it: replace raw tables and selects, and split `styles.css`.
