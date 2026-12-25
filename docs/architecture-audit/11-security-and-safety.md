## 14. Security and trading safety

### Top findings

**F1. MT5 resting orders survive Stop, Pause and the kill switch** ✔
- **Evidence:** `mt5/bots.py` stop/pause and `mt5/risk.py:cancel_queued_openings` cancel only *queued* rows. `close_all` closes positions only. The Expert Advisor places pending orders as good-till-cancelled.
- **Impact:** after you stop a bot, a limit order can still fill into an unmanaged position. Demo money today.
- **Recommendation:** Stop, Pause, kill and Close all also cancel the app's resting orders.
- **Priority:** P0. **Risk:** a manual order you meant to keep; cancel only app-owned ones.

**F2. India global kill switch misses manual steps** ✔
- **Evidence:** only the live runner and order-flow runs read `global_kill_on`; `paper/service.py` uses the account switch alone.
- **Impact:** the screen says entries are blocked on every account, but a Step still opens one.
- **Recommendation:** one `entries_blocked()` check used by every path. **Priority:** P0. **Risk:** low.

**F3. Synthetic prices on real-named instruments** ✔
- **Evidence:** `ensure_market_data` creates them on a read; `api/live.py` keeps extending them. The mixing guard covers futures and options only, so CSV or synthetic bars can enter a real index or stock.
- **Impact:** invented NIFTY prices feed charts and backtests (labelled SYNTHETIC).
- **Recommendation:** a source per bar; never generate or extend for an instrument with a broker token; connect the chart to real history.
- **Priority:** P1. **Risk:** some charts become empty until real data is loaded.

**F4. Ambiguous broker replies become "rejected"** ✔
- **Evidence:** the Expert Advisor treats every code except done or placed as rejected.
- **Impact:** if a timeout follows acceptance (assumed MT5 behaviour, not observed), a position exists that no bot owns.
- **Recommendation:** send no result for those codes so they go `unknown`. **Priority:** P1.

**F5. India paper bookkeeping**
- No lock on account writes, so two steps can lose a cash entry ✔
- Option positions are valued at cost, so losses show as zero ✔
- A futures position open into expiry is never settled.
- There is no way to close a paper position.
- **Priority:** P1.

**F6. Flattrade socket can hang while showing "connected"** ✔
- **Evidence:** no receive timeout and no socket ping. **Recommendation:** a watchdog. **Priority:** P1.

**F7. Backups** ✔
- The script passes a `postgresql+psycopg://` address to `pg_dump`, which does not accept it. `backups/` is not git-ignored. Nothing schedules it.
- **Priority:** P0 before relying on any data.

### Deployment and access

| Finding | Severity |
|---|---|
| Production override does not mount the gold recordings folder ✔ | High |
| Session cookie loses `Secure` behind the documented proxy | Medium |
| No login throttling | Medium |
| Exposing the dev backend for MT5 publishes a seeded default password | Medium |
| Production mode is opt-in (`ENVIRONMENT` not set by the override) | Medium |
| A deactivated user's bridge and webhooks still work | Medium |
| No restart policy or backend health check | Medium |

No hard-coded live secrets were found in the pattern scan, and `.env` is ignored by git. Dependency vulnerabilities and git history were **not** scanned.

## 22. Prioritised issues

| ID | Issue | Severity | Location | Effort |
|---|---|---|---|---|
| S-01 | Uncommitted work | Critical | whole tree | S |
| S-02 | Resting orders survive stop/kill ✔ | High | `mt5/bots.py`, `mt5/risk.py` | M |
| S-03 | Global kill misses manual step ✔ | High | `paper/service.py` | S |
| S-04 | Backup fails ✔ | High | `backend/scripts/backup.sh` | S |
| S-05 | Recordings lost on prod redeploy ✔ | High | `docker-compose.prod.yml` | S |
| S-06 | Synthetic on real instruments ✔ | High | `data/provision.py`, `api/live.py` | M |
| S-07 | Ambiguous replies rejected ✔ | Medium | `AlgoBridge.mq5` | S |
| S-08 | Unknown account shown as DEMO ✔ | High | `HeaderBar.tsx` and two more | S |
| S-09 | Header and chart accounts differ ✔ | High | `useBrokerSource.ts` | S |
| S-10 | Paper: no lock, option marks, expiry, no close | Medium | `paper/`, `live/steps.py` | M |
| S-11 | Old bars replayed as live after re-enable | Medium | `live/steps.py` | S |
| S-12 | Late bars skip bot exits; signals have no maximum age | Medium | `mt5/engine.py`, `signals/sources.py` | M |
| S-13 | Feed hang ✔; minute bars can be lost or lack the last one | Medium | `live/` | M |
| S-14 | MT5 history uses today's time offset for all dates (effect suspected) | High if DST | `AlgoBridge.mq5` ✔ | M |
| S-15 | No MT5 alerts | Medium | `mt5/` | M |
| S-16 | Cookie, throttling, default password, production flag | Medium | `api/auth.py`, `infra/` | S |
| S-17 | VWAP bots, stop slippage, engine differences | Medium | `mt5/bots.py`, `backtest/` | M |
| S-18 | No Postgres in CI; dependencies unlocked | Medium | `.github/` | S |
