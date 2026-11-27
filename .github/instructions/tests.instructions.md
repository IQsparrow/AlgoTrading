---
applyTo: "**/tests/**,**/*.test.ts,**/*.test.tsx"
---
# Test rules
- A test must be able to fail: prove a new invariant test fails when the bug is introduced.
- No sleeping on wall-clock time; inject the clock.
- No network or broker calls; use fakes.
- Postgres-only behaviour needs a Postgres-marked test (SQLite hides type and constraint errors).
- Do not delete, skip or loosen a test to make a change pass; report it.
