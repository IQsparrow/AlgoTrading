# Visible depth heatmap

Code: `backend/app/india_orderflow/{heatmap,stream}.py`, `frontend/src/components/india-orderflow/IndiaHeatmapTab.tsx`, `frontend/src/lib/indiaHeatmap.ts`. Shared with gold: `useHeatChart.ts`, `HeatButtons.tsx`, `flowHeatmap.ts`, `flowHeatmapDraw.ts`. Screen: `India › OrderFlow › Heatmap`.

**From memory for now.** It was built before the recording (phase 3): it begins empty each time the feed starts, and saving the watch list starts the feed again. Earlier days cannot be shown yet.

## One column

One column is the order book at the end of one second, by our clock: quantity by price, best bid and ask, last price.

| Case | What the column holds |
|---|---|
| Between the deepest bid and the deepest ask | The quantity; 0 means nothing rested there |
| Outside that range | Nothing: unknown, drawn as stripes |
| No message for 5 seconds or more | The last book, marked `stale`: a yellow strip under the chart |
| One side empty, a refused book, a missed change, a broken connection, a closed market | No column: a striped gap |

A wider price row is shown only when the feed covers all of its prices. Between two messages the book does not change, so columns are made when the next message comes or when a screen asks; no timer runs.

## Kept in memory

60 minutes for each contract; 15 minutes when the feed sends more than 50 levels a side. Measured on the Mac on 2026-12-26 with 20 contracts and two books a second each: 28 MB for the full hour of 5 levels (0.5 ms of work a second), 53 MB for 15 minutes of 200 levels (2.6 ms a second). A full hour of one contract is 0.7 MB when a screen opens it, in parts of 60 columns; after that only new seconds are sent.

## Colours and options

- **Colour scale:** straight up to the largest 1% or 5% of the quantities in the loaded minutes, or logarithmic. The strength is therefore relative to what is loaded, not to the whole day.
- **Colour:** bids and asks apart (green and red), amber, or grey. A row that holds both the best bid and an ask counts as bids.
- **Hide below:** smaller quantities are drawn as nothing. The step is about 3%, so a quantity just under the limit can still show.
- **Candles:** 1 or 5 minutes, from the last price at the end of each second. A high or low inside a second can be missed.
- Zoom and move in time and price, pause, back to live, save as a picture. The picture says `SIMULATED` when it is.

No trades are drawn: the free feed does not send them. When a quantity goes away the screen does not say why, because the data does not.

## Open

- "Equals the recorded depth, cell by cell" can only be tested when recordings exist (IOF-013). Until then it is tested against the books that were fed in, 400 random ones included.
- Session boundaries: at most the last hour is shown, so a break shows as a gap. A line between days comes with recordings.
