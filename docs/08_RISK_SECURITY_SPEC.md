# 08 — Risk & Security Spec

## PART A — Deterministic Risk Engine

### A.1 Principle
Risk management is a **core service**, independent of strategy and AI logic. It is **authoritative**: every order intent (paper or live) passes it. AI can produce signals but can never modify or bypass risk controls.

### A.2 Controls (Phase 1)
| Control | Scope | Enforcement |
|---------|-------|-------------|
| Max order qty | per order | reject if qty > limit |
| Max notional value | per order | reject if qty*price > limit |
| Max open positions | per account | reject if would exceed |
| Max concurrent orders | per account | reject/queue |
| Per-trade loss limit | per trade | force exit / block re-entry |
| Daily loss limit | per account | halt new entries for the day |
| Instrument allowlist | per account | reject disallowed instruments |
| Session / expiry check | per order | reject outside session / near expiry (F&O later) |
| Stale-data check | per signal | reject if latest bar older than threshold |
| Abnormal spread check | per order | reject if spread > threshold (F&O/Forex later) |
| Duplicate-order prevention | per order | idempotency key UNIQUE |
| Kill switch (account + global) | account/global | block all new orders instantly |

### A.3 Evaluation Flow
```
order_intent → risk.check(account_state, intent)
   → returns Decision{approved: bool, rule?, reason?, snapshot}
   → every decision logged to risk_events (append-only, auditable)
```

### A.4 Properties
- **Versioned:** risk profiles are versioned; changes auditable.
- **Deterministic & tested:** unit tests per rule; property tests for limit boundaries.
- **Explicit:** rejections return machine + human readable reason.
- **Fail-safe:** if risk state can't be determined, **deny** (not allow).

## PART B — Security

### B.1 Scope (Phase 1, single user, VPS)
- **Auth:** single-user login, JWT access tokens, bcrypt/argon2 password hashing, short token TTL + refresh.
- **Secrets:** never in code/repo. Use `.env` (gitignored) + VPS env vars; later a secret store. Broker keys (Phase 4) stored encrypted at rest, referenced not inline.
- **Transport:** HTTPS/TLS at the VPS reverse proxy (Caddy/Nginx) in front of Docker.
- **Audit:** `audit_log` for config/risk/account changes; append-only.
- **Input validation:** Pydantic everywhere; strict schemas; no arbitrary code execution (see DSL spec).
- **DB:** least-privilege DB user; parameterized queries (ORM); backups.
- **Rate limiting:** basic API rate limits; broker/API rate limiting (Phase 4).

### B.2 Data Integrity
- Decimal money everywhere; append-only ledgers; reconciliation from source-of-truth tables.
- Idempotency keys prevent duplicate side effects.

### B.3 Operational Safety
- Kill switches (account + global).
- Clear PAPER vs LIVE separation in UI and API.
- Controlled recovery after outages (reconcile before act).

### B.4 SEBI 2026 Readiness (Phase 4 — live only, documented now)
When enabling Indian live execution, additionally required:
- **Static IP** whitelisted with broker (order placement).
- **OAuth** authentication + **2FA**.
- **Order tagging** with exchange-provided unique IDs.
- Possible **exchange registration + algo ID** above orders/sec threshold.
- Verify current broker API + SEBI/exchange requirements before go-live.
> Phase 1–3 (research/backtest/paper/AI) are **not** subject to these live-execution rules.

### B.5 Security Acceptance
- [ ] No secrets in repo (CI secret-scan).
- [ ] All money paths Decimal (test-enforced).
- [ ] Risk engine denies on indeterminate state (tested).
- [ ] Audit log captures risk/account/config changes.
- [ ] Kill switch verified to block new orders instantly.
