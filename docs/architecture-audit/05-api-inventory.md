## 08. API inventory

All under `/api/v1`. **U** signed in, **O** owner, **T** token in body, **P** public.

| Area | Routes | Access |
|---|---|---|
| auth, users | 8 | P, U, O |
| health, system, home | 5 | P, U, O |
| instruments, candles, data, live, indicators, models | 11 | U; writes O |
| market, fno, fx | 23 | U, O |
| broker, broker-connections, tick and depth | 24 | O, U, one public callback |
| mt5 | 45 | U; six bridge routes T |
| strategies, import, backtests, sweeps | 20 | U |
| paper, signals | 21 | U; webhook T |
| rates, alerts, ai, telegram | 37 | U, O |
| orderflow (gold) | 50 | U; control O |
| india-orderflow | 6 | O |
