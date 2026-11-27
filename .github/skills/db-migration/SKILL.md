---
name: db-migration
description: Recipe for any model or schema change with Alembic.
---
# DB migration

1. Change the model in `backend/app/db/models.py`.
2. New file in `backend/migrations/versions/` with the next number. Never edit an old migration.
3. Write both `upgrade` and `downgrade`. Backfill data inside the migration when old rows need it.
4. Constrain values (enum or CHECK) for any status/source column.
5. Test on Postgres: upgrade head, downgrade one, upgrade head; `alembic check` shows no drift.
6. Add a Postgres-marked test if behaviour depends on types or constraints.
