---
name: ui-component
description: Recipe for adding a React screen, panel or form with tests.
---
# UI component

0. Read the `ui-layout` skill first: where the screen goes, the one-banner rule, tokens only, and the 390 px check.
1. Look at a similar component in `frontend/src/components/` and follow its structure and styling.
2. Data via `src/api/*` only; add types to `types.ts`.
3. States: loading, empty, error, data. Disable actions while a request is running.
4. Show source and mode labels from the API (SYNTHETIC/REAL, PAPER/LIVE PAPER, "rates to review", "assumed").
5. Names over IDs: show symbol, expiry, strike, not UUIDs. Times in IST.
6. Pure formatting/logic goes to `src/lib/` with a unit test; component gets a vitest test.
7. `npm run lint`, `npm run test`, `npm run build`; then walk it in the browser.
