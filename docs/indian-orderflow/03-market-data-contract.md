# Indian OrderFlow — market data contract, free and paid

The module starts on a free feed and must take a paid one later **without a rewrite**. This page says what every provider has to deliver, which shapes of feed the engines accept, and how that is proven before any money is spent.

Status: approved and built for phase 1, 2026-12-25 (`app/india_orderflow/providers/base.py`; tests in `tests/india_feed_kit.py`). Facts about Upstox Plus are from Upstox's pages (`02-upstox-integration.md`). Figures for Dhan, Zerodha and other vendors are **as named in the request and not checked**; each is checked from its own documentation when the owner chooses it.

## 1. The rule

Engines, recordings, rules and screens never ask "which provider is this?". They ask "what can this feed prove?". A provider answers with its capabilities (section 3) and sends events in the common form (section 4). Changing or adding a provider is one new adapter file, its tests, and nothing else.

## 2. Feed shapes the design accepts

| What can differ | Free feed today | What a paid feed may bring | How the design takes it |
|---|---|---|---|
| Depth levels a side | 5 | 20, 30, 200 or the whole book | The number is data, never a constant. Ladder, heatmap and walls read it from the capabilities |
| How the book arrives | A whole picture per update | A first picture plus changes; or bids and asks in separate messages | Two book modes: `PICTURE` (replace) and `CHANGES` (apply, with a first picture). A provider names its mode. Bids and asks may arrive apart; the book is shown only when both sides are of the same moment |
| Sequence numbers | None | Yes | With them: a missing number drops the book and marks a gap (as the gold book does), and the quality may be `VERIFIED`. Without them: `PROVIDER_AGGREGATED` at best |
| Trades | None; only last price, last quantity and day volume | Every trade, perhaps with its side | A `Trade` event exists in the contract from the start. Footprint, delta and CVD read only `Trade` events. With a side they are verified; without, estimated and labelled |
| Orders at a level | No | Yes | An optional field; shown when present |
| Depth on its own connection | No | Often: a second socket, with a smaller instrument limit than prices | A provider may run several connections. Each instrument has a **depth plan**: which mode it gets within the limits |
| Instrument limits | 2,000 at 5 levels | For example 50 instruments at 30 levels (Upstox Plus) | The owner ranks the watch list; the best depth goes to the top of it, the rest get what is left. The screen shows which depth each instrument has |
| Sign-in | A pasted read-only token | Daily login, API key with a paid plan, static IP | Auth kinds of the broker plug-in (`token`, `redirect`). A plan that ended is a named state, not a silent fall-back |
| Past data | Candles | Past depth or trades | `history_candles`, and optional `history_depth`, `history_trades`. Replay takes vendor history through the same events |
| Who may see it | The account holder | A licensed feed may allow more | A capability. Routes are owner only unless the provider states otherwise **and** the owner turns it on |
| Cost | 0 | Monthly | Shown on the Connections screen. The app never moves to a paid provider by itself |

## 3. Capabilities

Each provider declares, per mode where it differs:

`provider`, `depth_levels`, `book_mode` (`PICTURE`, `CHANGES`), `sequence` (yes, no), `trades` (`NONE`, `PRINTS`, `WITH_SIDE`), `order_count`, `open_interest`, `history` (candles, depth, trades), `max_instruments` per mode, `connections`, `may_be_shown_to_others`, `cost_note`.

Each value also has a **proof state**: `DOCUMENTED` (read in the provider's pages), `VERIFIED` (seen in real messages), `NOT_YET_TESTED`. A screen that depends on a capability says which it is. Only `VERIFIED` unlocks a figure marked as verified.

| Provider | Depth | Book | Sequence | Trades | Checked |
|---|---|---|---|---|---|
| `UPSTOX_STANDARD` | 5 | Picture (to confirm) | No | None | Documentation, 2026-12-25 |
| `UPSTOX_PLUS` | 30 for 50 instruments, 5 for the rest; 5 connections | Same message format | No | None | Documentation, 2026-12-25; price not found |
| `DHAN_STANDARD`, `DHAN_PRO` | 20, 200 (per the request) | Not checked | Not checked | Not checked | No |
| `ZERODHA` | Not checked | Not checked | Not checked | Not checked | No |
| `CUSTOM_LICENSED_FEED` | Any | Any | Any | Any | When chosen |
| `REPLAY` | As recorded | As recorded | As recorded | As recorded | – |

Note for the owner: on Upstox, paying for Plus adds depth (30 levels) and more connections. By the documentation it does **not** add trades with a side, so it would not turn on verified footprint, delta or CVD. A feed with real trades is a different purchase.

## 4. Events

| Event | Always | When the provider has it |
|---|---|---|
| `Tick` | provider, instrument, exchange time, arrival time, last price, quality | last quantity, day volume, open interest, average price, total buy and sell quantity |
| `BookPicture` | provider, instrument, times, levels a side (price, quantity), how many levels the provider sends | order count, sequence |
| `BookChange` | provider, instrument, times, changed levels, sequence | order count |
| `Trade` | provider, instrument, exchange time, price, quantity, trade number | side, and how the side is known (`EXCHANGE`, `ESTIMATED`) |
| `FeedStatus` | connection, market state, plan state (active, ended) | per-connection limits in use |

Prices are whole ticks, quantities whole units, times UTC milliseconds. An event that breaks the form is refused and counted, not repaired.

## 5. One name for a contract

A contract has **one id of our own**, built from the exchange's facts: exchange, underlying, expiry, strike, type (for example `NSE_FO:NIFTY:2026-12-29:FUT`). Each provider's own key (Upstox `instrument_key`, another vendor's security id) is kept beside it in a mapping.

- A recording made on one provider and a recording made on another are the same contract and can be found together.
- Changing provider does not orphan history, rules or alerts.
- A provider's key is never stored as the contract's name.

## 6. What never happens

1. **Two providers' books are never merged.** One instrument has one depth source at a time. If the owner changes it, the old book is dropped and the change is an event in the recording.
2. A recording keeps its provider and its depth. A five-level session replays as five levels for ever; it is not "upgraded".
3. Figures from different providers are compared only side by side, each with its label.
4. Losing a paid plan never turns into guessed data. The capability goes, the screens that need it switch off and say why.

## 7. Proven before paying

Done in phase 1 for the book, the depth plan and the feed health; heatmap, walls, footprint and the screens follow with their phases. The engines and screens are built and tested against **simulated providers of every shape**. Those below are used in tests only; two more can be started on the screen: `Simulated Indian market` (5 levels) and `Simulated paid feed` (200 levels):

| Simulated provider | Proves |
|---|---|
| 5 levels, pictures, no trades | The free case |
| 30 levels for some instruments, 5 for the rest | Depth plans and mixed depth on one screen |
| 200 levels, changes with sequence numbers, a dropped message | Gap handling, `VERIFIED` quality, a tall ladder and heatmap |
| Bids and asks in separate messages | A book is shown only when both sides agree in time |
| Trades with a side | Verified footprint, delta and CVD turn on by themselves |
| Trades without a side | The estimate path and its label |
| A plan that ends in mid-session | Screens switch off with a reason |

Every real adapter must pass one shared set of contract tests (the way `tests/broker_kit.py` works for brokers today). So when a paid feed is bought, the work is its adapter and a live check, not the engines.

## 8. What a paid step costs in work

| Step | Work |
|---|---|
| Upstox Standard to Plus | A setting and the depth plan; same token, same message format |
| A second vendor for depth | One adapter, its contract tests, a key mapping, a live check |
| A feed with real trades | One adapter; footprint, delta and CVD screens are already there and turn on |
| Storage for 200 levels | Decided by measurement; the file format already holds any number of levels |
