# Indian OrderFlow — what the feed can prove

Footprint, delta and CVD need every trade and the side that started it. This page records what is known about the Upstox Standard feed. **State on 2026-12-25: documentation read, no real message looked at yet.** The counting is built (`app/india_orderflow/validation.py`) and starts with the first real connection.

States: `VERIFIED_SUPPORTED`, `PARTIALLY_SUPPORTED`, `ESTIMATED_ONLY`, `NOT_SUPPORTED`, `NOT_YET_TESTED`.

| # | Question | Documentation | State | Test with real messages |
|---|---|---|---|---|
| 1 | Every single trade | Says nothing | NOT_YET_TESTED | Compare the growth of `vtt` with `ltq` on each update. If volume often grows by more than the last quantity, trades were joined or skipped |
| 2 | Last traded quantity | `ltq` exists | NOT_YET_TESTED | Present and plausible on each update |
| 3 | Day volume | `vtt` exists | NOT_YET_TESTED | Never falls; equals the day's candle volume at the close |
| 4 | Trade time | `ltt` exists | NOT_YET_TESTED | Changes with trades; compare with `currentTs` |
| 5 | Side of the trade | **No such field** | NOT_SUPPORTED | – |
| 6 | Trades at bid and at ask, each | No such field | NOT_SUPPORTED | – |
| 7 | Unbroken order of events | **No sequence number** | NOT_SUPPORTED | Loss can only be suspected (time gaps, reconnects), never proven absent |
| 8 | Sampling | Says nothing | NOT_YET_TESTED | Updates per second against trades per second from question 1 |
| 9 | Missing updates | Cannot be seen directly | NOT_YET_TESTED | Day volume against the candle; gaps longer than normal |
| 10 | Past trades | Candles only; no trade history is offered | NOT_SUPPORTED | – |

## How it is counted

For every update in which the day's volume grew, the growth is compared with the last traded quantity: equal means one trade was seen, larger means trades were joined or skipped. After 500 such steps the check answers `ESTIMATED_ONLY` when at most 5% are unexplained, otherwise `NOT_SUPPORTED`. It can never answer "verified". The 5% is a first value, to be set again from a full session.

## What follows

- **Verified footprint, delta and CVD: not possible on this feed**, whatever questions 1 to 4 show, because the side is never sent.
- An **estimated** side (trade at the ask counts as a buy, at the bid as a sell, otherwise the direction of the price) is possible if question 1 comes out well. The app already does this for Flattrade prints and marks it as an estimate. It would be shown the same way and could be switched off.
- If question 1 comes out badly, even the estimate is switched off and the screen says why.
- Phase 7 fills in this table from at least one full recorded session and decides.
