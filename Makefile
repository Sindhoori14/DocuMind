.PHONY: help up down db-upgrade api-dev web-dev lint test-unit test-integration

help:
	@echo "DocuMind Developer Targets:"
	@echo "  make up               Start backing Docker services (Postgres, Redis, MinIO)"
	@echo "  make down             Stop backing Docker services"
	@echo "  make db-upgrade       Apply Alembic migrations"
	@echo "  make api-dev          Run FastAPI dev server"
	@echo "  make web-dev          Run Next.js dev server"
	@echo "  make lint             Run ruff, mypy, eslint, and tsc"
	@echo "  make test-unit        Run backend + frontend unit tests"
	@echo "  make test-integration Run Postgres/Redis/MinIO integration tests"

up:
	docker compose up -d postgres redis minio minio-init

down:
	docker compose down

db-upgrade:
	cd apps/api && alembic upgrade head

api-dev:
	cd apps/api && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

web-dev:
	cd apps/web && npm run dev

lint:
	cd apps/api && ruff check app tests && mypy app
	cd apps/web && npm run lint && npm run typecheck

test-unit:
	cd apps/api && pytest tests/unit
	cd apps/web && npm test

test-integration:
	cd apps/api && pytest tests/integration
