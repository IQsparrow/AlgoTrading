# UI Mockups (design preview — NOT app source)

These are **standalone static HTML/CSS files** used only to verify the look & feel
before we build the real React UI. They **do not touch** `frontend/src` or any app code,
and are not wired into the build. Delete this folder anytime.

## What's here

Open **`index.html`** first — it's a hub linking every page.

| File | Purpose |
|------|---------|
| `index.html` | Mockup hub — links to all pages below |
| `landing.html` | Public marketing/landing page (hero, feature grid, how-it-works, CTA, footer) |
| `workspace.html` | Logged-in dashboard (sidebar nav, KPI cards, chart, movers list, positions table, kill-switch dialog) |
| `charts.html` | Charts UI — watchlist by category (Index/Equity/F&O), timeframes, indicators, volume, bar replay |
| `intraday.html` | Intraday trade terminal — MIS/CNC/NRML, market depth, order ticket (qty/type/SL/target), positions |
| `options.html` | Options / F&O — option chain (CE/PE, OI, chg-OI bars, IV, ATM), Greeks, PCR, max pain, payoff |
| `forex.html` | Forex (global-sim) — pairs with bid/ask, FX sessions, weekend gaps, pip/lot math, spread-aware order ticket (simulation only, GLOBAL-SIM badge) |
| `studio.html` | Strategy Studio — node palette · flow canvas · inspector, versioned/validated DSL |
| `backtest.html` | Backtest report — equity & drawdown curves, metrics, itemised Indian cost model, trade log |
| `shared.css` | Shared "Quantis" design tokens + components used by all in-app pages |

## Design concept — "Quantis" (Hedgewall-inspired, own identity)

- **Editorial dark fintech**: near-black cool background, generous whitespace, oversized display headlines.
- **Fonts**: Space Grotesk (display), Inter (body), JetBrains Mono (numbers/data).
- **Unique accent**: aurora teal → violet gradient (vs. Hedgewall's plain accent) so it's distinct.
- **Data colors**: green = up/long, red = down/short — used only on data, not chrome.
- **Composable panels**: the "arrange the views you need side by side" pattern.
- **Reusable building blocks** demonstrated: top nav, sidebar, KPI cards, feature cards,
  chart slot, OI-style list, data table, tabs, pills/badges, pricing cards, danger dialog.

## How to preview

Just open the files in a browser:

```bash
open "mockups/landing.html"
open "mockups/workspace.html"
```

Or serve the folder:

```bash
cd mockups && python3 -m http.server 4000
# then visit http://localhost:4000/landing.html
```

## Next step

Once you approve the direction (colors, fonts, layout), we translate these into the real
`frontend/src` React app using **Tailwind + shadcn/ui** (per `AGENTS.md`), reusing these
exact tokens and components. Tell me what to change — accent color, density, fonts, page
structure — and I'll update the mockups first, then build for real.
