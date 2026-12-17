.PHONY: setup services migrate seed revision dev test lint gen
.PHONY: eval searches claims attacks

setup:            ## install all JS and Python deps
	pnpm install
	uv sync --all-packages
	@test -f apps/api/.env || cp .env.example apps/api/.env
	@test -f apps/worker/.env || cp .env.example apps/worker/.env
	@test -f apps/web/.env.local || echo "API_INTERNAL_URL=http://localhost:8000" > apps/web/.env.local

services:         ## start Postgres (pgvector) and Redis
	docker compose up -d db redis

migrate:          ## apply migrations and checkpointer tables (needs `make services`)
	cd apps/api && uv run python -m app.migrate

seed:             ## load the demo operators, counters and staff (prints passwords once)
	cd apps/api && uv run python -m app.seed

revision:         ## new migration from model changes: make revision m="add users"
	cd apps/api && uv run alembic revision --autogenerate -m "$(m)"

dev:              ## run web, api and worker with hot reload
	pnpm dev

test:
	pnpm test

lint:
	pnpm lint && pnpm typecheck

eval:             ## score lost reports with the real model; args=--no-model is free
	cd apps/api && PYTHONPATH=. uv run python ../../evals/lostfound/run.py $(args)

searches:         ## score and time public search; free. args='--items 3000' for a busier network
	cd apps/api && PYTHONPATH=. uv run python ../../evals/lostfound/searches.py $(args)

claims:           ## judge 200 ownership claims with the real model; args=--no-model is free
	cd apps/api && PYTHONPATH=. uv run python ../../evals/lostfound/claims.py $(args)

attacks:          ## try to trick the real model; args=--no-model is free
	cd apps/api && PYTHONPATH=. uv run python ../../evals/lostfound/attacks.py $(args)

gen:              ## regenerate the TS client after changing API schemas
	pnpm gen:client
