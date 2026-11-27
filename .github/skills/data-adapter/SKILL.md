---
name: data-adapter
description: Recipe for adding a data source, importer or broker market-data adapter.
---
# Data adapter

1. Implement behind the existing interface (`backend/app/data/adapters/base.py` or `broker.py`). Engines stay unchanged.
2. Column/layout maps live in one module. Unknown layout → clear refusal listing missing names. Never guess a real layout; use `scripts/inspect_fno_file.py`.
3. Quality flags on ingest; idempotent re-import (second run inserts 0).
4. Source label on every row (SYNTHETIC or REAL); never both in one series.
5. Network sources: retry with backoff on transient errors only, rate limit, secrets from settings only and never logged. Market data only — no order methods.
6. Tests use fixtures and fakes; no real network. Mark real-file conformance as unverified until the owner runs it.
