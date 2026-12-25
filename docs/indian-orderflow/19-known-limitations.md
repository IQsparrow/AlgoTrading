# Indian OrderFlow — known limits

Known on 2026-12-25, from the documentation. Updated as phases are built.

1. **Five levels a side.** The heatmap is a thin band around the price. What rests further out is unknown and is drawn as unknown, not as empty. Until recordings exist it is kept in memory only and begins again with every start of the feed.
2. **No side on trades.** Footprint, delta and CVD can only be estimates, and only if the feed shows enough trades. See `09-feed-capability-validation.md`.
3. **No sequence numbers.** Lost messages cannot be proven absent. A reconnect or a long silence is marked; a quiet loss inside a connection would not be seen.
4. **Volume by price is an estimate.** It comes from the growth of the day's volume at the last price.
5. **A level that goes away has no known reason.** Traded, cancelled or just pushed out of the best five: the feed does not say. The screen says "no longer visible".
6. **Prices arrive as floating-point numbers** and are put on the tick grid; one off the grid is refused.
7. **Past depth does not exist.** Replay works only for sessions the app recorded itself.
8. **Expired contracts** need Upstox Plus. History for them is what the app recorded.
9. **One person.** The data may be shown to the account holder only.
10. **Paper fills are assumptions.** Five visible levels do not prove that an order would have filled there.
11. **Market hours.** 09:15 to 15:30 IST on trading days. The holiday list in the app is still empty (task LP-00).
