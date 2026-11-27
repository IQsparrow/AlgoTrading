---
applyTo: "backend/**"
---
# Backend rules
- `Decimal` for money, price, P&L; never `float` (only inside `app/options/pricing.py`, D52).
- UTC in storage; IST through `app/core/time` / `app/core/sessions`.
- Routes thin; logic in services; engines pure and deterministic.
- Errors through the project error model (`app/core/errors`), 422 with path-addressed details for validation.
- New migration for every schema change; never edit old ones; test upgrade and downgrade.
- Every new behaviour has a pytest test. Run `ruff check .` and `pytest -q` before reporting.
- Never log secrets or tokens.
