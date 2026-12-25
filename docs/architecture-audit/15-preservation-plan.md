## 20. Code preservation plan

| Module | Class | Reason | Risk if changed |
|---|---|---|---|
| Money, time, security | **KEEP** | Disciplined and tested | High |
| Strategy document and engine | **KEEP** | Provider-independent | High |
| Simulator and exit fills | **KEEP** | No look-ahead found | Changes results |
| MT5 checks and hand-out | **KEEP**, fix F1 and F4 | Strong core | High |
| Order-flow engines | **KEEP** | Well tested | Medium |
| Paper service | **IMPROVE** | Lock, marks, close | Medium |
| Live feed | **IMPROVE** | Watchdog, minute bars | Medium |
| `components/ui`, chart workspace, nav | **KEEP** | Reused widely | Low |
| Three chart panes | **REFACTOR** | Shared frame | Medium |
| Stop/target and day helpers | **MERGE** | Drift | Changes results |
| Candle rebuild paths | **MERGE** | Three India copies | Medium |
| Gold and India DOM screens | **MERGE** | Same ladder | Low |
| `market/orderflow`, recorder | **DEFER**, then **REMOVE CANDIDATE** | Only after India OrderFlow records | Loses a feature |
| Redis, Tailwind packages, parquet setting | **REMOVE CANDIDATE** | Appear unused | Verify first |
| Anything for **REPLACE** | None | No evidence for it | – |

Nearly all of it can be kept. I will not put a percentage on that.
