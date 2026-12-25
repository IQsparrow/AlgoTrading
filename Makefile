# One-line project commands. See docs/23_MAINTENANCE.md.
# --env-file lets the compose file read settings such as BACKEND_BIND_ADDR from the root .env.
COMPOSE = docker compose --env-file .env -f infra/docker-compose.yml
BACKEND_PY = backend/.venv/bin

.PHONY: help up down sample-up sample-down restart-backend check check-backend check-frontend migrate-check clean hygiene

help:
	@grep -E "^[a-z-]+:.*##" Makefile | sed "s/:.*## /  -  /"

up: ## start the dev stack
	$(COMPOSE) up -d --build

down: ## stop the dev stack (keeps data)
	$(COMPOSE) down

SAMPLE = docker compose -f infra/docker-compose.sample.yml

sample-up: ## a second copy on sample data only, at http://127.0.0.1:5175
	$(SAMPLE) up -d --build

sample-down: ## stop the sample-data copy (keeps its data)
	$(SAMPLE) down

restart-backend: ## restart the backend container (applies migrations)
	$(COMPOSE) restart backend

check: check-backend check-frontend ## run every check that CI runs

check-backend: ## backend lint, types, tests
	cd backend && .venv/bin/ruff check . && .venv/bin/mypy app && .venv/bin/python -m pytest -q

check-frontend: ## frontend lint, tests, build
	cd frontend && npm run lint && npm run test && npm run build

migrate-check: ## migration down/up and drift check on the dev database
	$(COMPOSE) exec -T backend sh -c "alembic downgrade -1 && alembic upgrade head && alembic check"

clean: ## remove caches and build output (never data, .env, venv or node_modules)
	find . -name ".DS_Store" -not -path "./frontend/node_modules/*" -not -path "./backend/.venv/*" -delete
	find backend -name "__pycache__" -type d -not -path "backend/.venv/*" -prune -exec rm -rf {} +
	rm -rf backend/.pytest_cache backend/.mypy_cache backend/.ruff_cache frontend/dist

hygiene: ## report clutter: untracked files, tracked junk, large files, TODOs
	@echo "== untracked (should be empty or intended)"; git status --short
	@echo "== tracked files that should not be"; git ls-files | grep -E "\\.DS_Store|__pycache__|\\.pyc$$|egg-info|node_modules|/dist/|\\.log$$|\\.bak$$|\\.orig$$|\\.env$$" || echo "none"
	@echo "== tracked files over 300 KB"; git ls-files -z | xargs -0 du -k 2>/dev/null | awk "\$$1>300" || true
	@echo "== TODO/FIXME count"; git grep -n -E "TODO|FIXME|XXX" -- backend/app frontend/src | wc -l
