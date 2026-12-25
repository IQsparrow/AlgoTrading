## 25. Open questions

1. Should the India kill switch also stop MT5 and order-flow paper on gold?
2. Which market matters most for the next month: NIFTY options or gold?
3. Is real-money trading a goal? It changes the priority of many Medium items.
4. Should the app be renamed from Ragent to Sparrow?
5. Where will it run: your Mac, the Windows VPS, or Linux?
6. Who implements: `CLAUDE.md` still says Copilot, while recent work was built by Claude.

**Unknown:** Flattrade timestamp zone and history depth; the broker's DST behaviour; Upstox on a real feed; how it performs on the VPS.

**Not inspected:** most frontend screens line by line, much of the order-flow analytics internals, test bodies, migration contents, dependency vulnerabilities, git history for old secrets. No phone-width sweep of all screens in this audit.

**Doc drift:** the order-flow tracker's table still shows phase 12 as TODO while its summary and the board say it is built.

## 26. Appendix – key files

| Topic | Files |
|---|---|
| Startup and config | `backend/app/main.py`, `core/config.py` |
| Database | `backend/app/db/models.py`, `backend/migrations/versions/` |
| Data | `data/provision.py`, `data/broker_history.py`, `api/live.py` |
| Brokers | `brokers/contract.py`, `brokers/registry.py`, `live/feed.py` |
| Strategies | `strategies/dsl.py`, `engine.py`, `validator.py`, `checks_v15.py` |
| Backtest | `backtest/service.py`, `simulator.py`, `exit_fill.py` |
| Paper | `paper/service.py`, `paper/engine.py`, `paper/risk.py` |
| MT5 | `mt5/orders.py`, `bots.py`, `engine.py`, `risk.py`, `mt5/AlgoBridge.mq5` |
| Frontend | `lib/nav.ts`, `components/shell/AppShell.tsx`, `ChartPanel.tsx` |
| Plan | `docs/BOARD.md`, `docs/orderflow/TASK_TRACKER.md`, `docs/indian-orderflow/PROGRESS.md` |
