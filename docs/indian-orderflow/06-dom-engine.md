# Price ladder (DOM)

Code: `backend/app/india_orderflow/{dom,stream}.py`, `frontend/src/components/india-orderflow/IndiaDomTab.tsx`. Screen: `India › OrderFlow › DOM`.

## Rows

One row covers 1, 2, 5, 10, 20, 50 or 100 ticks, 5 to 100 rows on each side of the middle price. A row carries the bids and asks at that price and their running totals from the best price outward.

| Cell | Means |
|---|---|
| A number | Everything that rests there |
| Empty | Nothing rests there |
| `?` | Beyond the last level the feed sent: unknown |
| A number with `+` | The row is only partly inside the known range: at least this much |

Traded quantity by price is not shown: the free feed does not send trades. It comes as an estimate with the volume profile (phase 6).

## Staying readable

- The rows stay where they are until the price has gone half the way to an end; then the ladder is centred again.
- The screen keeps the best prices in view. Scrolling by hand stops that; `Back to the price` starts it again.
- `Pause` holds the picture and says from when it is. The data goes on behind it.

## Load

The server makes a message only when the last one has gone out, at most ten a second, so packets are never passed on one by one and a slow browser never holds up the feed. Measured on the Mac on 2026-12-26: a ladder of 201 rows from a 200-level book takes about 0.4 ms on the server. In the browser no task was longer than 50 ms, at two updates a second. Only changed rows are drawn again; a list that draws only the visible rows was not needed for 201 rows.

Not shown yet: the number of orders at a price. Upstox does not send it; a provider that does needs one more column.

There is no order button, and no order code in this module.
