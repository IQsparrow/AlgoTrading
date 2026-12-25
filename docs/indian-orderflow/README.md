# Indian market OrderFlow

Order-flow research screens for Indian futures and options inside this app, on the **free Upstox Standard feed** (0 rupees a month). Private use by the owner. No order can be placed.

**State on 2026-12-26: phases 0, 1 and 2 are built and in the app (feed, Feed health, price ladder, watch list), and the live heatmap of phase 4. They wait for the check with a real token in an open market.**

## Read in this order

| Page | What |
|---|---|
| `00-repository-audit.md` | What the app has, what is reused, what is missing |
| `01-architecture.md` | The proposed design, rules, storage, screens, API |
| `02-upstox-integration.md` | What Upstox's own pages say (checked 2026-12-25), and what is still open |
| `03-market-data-contract.md` | **Free today, paid later:** what every provider must deliver, which feed shapes are accepted, how that is proven before paying |
| `04-orderbook-engine.md` | How the book is kept, what is known, every figure's formula |
| `05-heatmap-engine.md` | The heatmap |
| `06-dom-engine.md` | The price ladder |
| `09-feed-capability-validation.md` | Whether footprint, delta and CVD are possible |
| `13-api-contract.md` | Routes and the live connection |
| `17-security-and-data-rights.md` | Who may see the data; how the token is kept |
| `19-known-limitations.md` | Limits of a free five-level feed |
| `BACKLOG.md` | Tasks IOF-001 to IOF-033 and the risks |
| `PROGRESS.md` | What was done, newest first |

The other pages of the request (liquidity, volume profile, replay, strategy, AI, database, testing, deployment, performance) are written when their phase is built, so that no page describes something that does not exist.

## Set up and run

1. The owner makes an analytics token on Upstox's Developer Apps page (read only, one year).
2. `Settings › Connections › Brokers › Add broker › Upstox`: paste the token, `Save`. It is stored encrypted.
3. `India › OrderFlow`: source `Upstox`, `Start`. Tabs: `DOM`, `Heatmap`, `Watch list` and `Feed health`. Without a token, use `Simulated Indian market`, or `Simulated paid feed` to see 200 levels.

In `.env` (all have defaults): `INDIAN_ORDERFLOW_ENABLED`, `INDIAN_ORDERFLOW_MAX_INSTRUMENTS`, `INDIAN_ORDERFLOW_STALE_SECONDS`.

| On the screen | Meaning |
|---|---|
| No Upstox token is saved | Step 2 is missing |
| Token ended | Upstox refused the token. Save a new one and press Start |
| Plan ended | The feed is not part of the account's plan |
| The contract list could not be read | Upstox's public file did not answer. The app tries again by itself |
| Stale, or No data | No message for some seconds, or the market is closed |

The contracts are chosen again every day at 08:00 IST. Stop the feed before deleting the Upstox connection.

## What to expect from a free feed

| Deliverable | On Upstox Standard |
|---|---|
| Live prices, five bids and asks, open interest | Yes |
| DOM, spread, imbalance | Yes, for the five visible levels |
| Heatmap | Yes, a thin band (five levels) |
| Large visible quantities and their life | Yes; the reason for a fall stays unknown |
| Recording and replay | Yes, from the app's own recordings |
| Volume profile, VWAP | Yes, as an estimate |
| Footprint, delta, CVD | **Not as verified figures.** Maybe as an estimate; decided by measurement |

## How it relates to the gold OrderFlow

`docs/orderflow/` is the gold module (Binance, under Forex). This is a second module that reuses its engines and screens' drawing code. The two never share a book or a figure.
