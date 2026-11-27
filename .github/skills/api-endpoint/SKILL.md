---
name: api-endpoint
description: Recipe for adding or changing a FastAPI route with schemas, auth, errors and tests.
---
# API endpoint

1. Check `docs/05_API_SPEC.md` style and an existing router in `backend/app/api/` for the pattern.
2. Pydantic request/response models; money as Decimal (serialized as string); timestamps UTC ISO.
3. Route is thin: auth dependency, owner scoping, call the service, map errors.
4. Validation errors → 422 with path-addressed details. Not found or not owned → 404.
5. Register the router; restart the backend container.
6. Tests: success, validation failure, auth/ownership, idempotency if it writes.
7. Add the typed client in `frontend/src/api/` only if the task includes the UI.
