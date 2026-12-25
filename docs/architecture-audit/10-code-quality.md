## 15. Code quality

| Issue | Evidence |
|---|---|
| Large files | `mt5/orders.py`, `db/models.py`, `backtest/simulator.py` (about 1,300 lines each), `paper/service.py`, `styles.css` (about 3,000) |
| Repeated logic | Trade lifecycle, stop rounding, "trading day", candle rebuild, polling, order-flow screens |
| Different behaviour between engines | Daily loss uses IST, UTC or 17:00 New York; stop rounding differs; only Forex adds slippage to stops |
| MT5 VWAP | Counted over the bot's window, not the day ✔ |
| Error shape | Validation errors differ from app errors |
| Reproducibility | Backend dependencies are not locked |
