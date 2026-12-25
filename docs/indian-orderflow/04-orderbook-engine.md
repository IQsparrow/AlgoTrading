# Order book

Code: `backend/app/india_orderflow/book.py`. One book per contract, held in memory by the one event loop, so no lock is needed.

## What it holds

As many levels as the provider sends: 5 on the free feed, 30 or 200 on a paid one. Prices are whole ticks, quantities whole units.

| Mode | How a message is used |
|---|---|
| `PICTURE` (Upstox) | Each message replaces the sides it carries |
| `CHANGES` | A first picture, then changes checked by sequence number |

## When there is no book

The book is emptied, with a reason, and is not shown as current:

- the connection broke, or a sequence number is missing (`GAP_DETECTED`);
- the best bid is not below the best ask, a price or quantity is not positive, or levels are out of order;
- bids and asks were sent apart by more than one second.

A quiet book is **kept** and labelled `STALE` after 5 seconds: an option can be quiet for long without anything being wrong. Outside market hours nothing is shown.

## What is known

From the deepest bid sent to the deepest ask sent. Inside that range a price without a level is truly empty. Outside it nothing is known. An empty side (a contract at its daily limit) is unknown too, and the other side is still shown.

## Figures

All from the visible levels only. None of them exists unless both sides are there.

| Figure | Formula |
|---|---|
| Spread | best ask − best bid |
| Middle | (best bid + best ask) / 2 |
| Ratio | visible bids / visible asks |
| Imbalance, best n levels | (bids − asks) / (bids + asks), −1 to +1; none when a side shows fewer than n |
| Microprice | (best bid × best ask quantity + best ask × best bid quantity) / both quantities |
| Weighted middle | the same with all visible quantity of each side |

"Broker's total bids" and "asks" are the provider's own totals for the whole book, shown beside these and never mixed in.
