## 11. Indian market vs Forex

**Mixed in shared tables, separated by `exchange`, `segment` and `data_source` strings.** Separate folders exist for `fx/` and `mt5/`, but branches sit in at least a dozen shared files.

| Item | State |
|---|---|
| Instruments | Generic table; no unique key; one token column holds a Flattrade token **or** an MT5 connection id |
| Candles | Generic; no source column |
| Timeframes | Several vocabularies ("1h" stored as "60m"; H4 as "240m") |
| Sessions | NSE hours hard-coded; no MCX; weekend special sessions dropped |
| Orders | Separate models. Partly justified: MT5 needs fractional lots |
| Risk | Separate engines |

**Recommendation:** keep separate execution. Share a small market profile (sessions, precision, day boundary, currency) in one place instead of string checks.
