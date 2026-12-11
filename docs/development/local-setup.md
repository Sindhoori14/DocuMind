# Local Development & Operations Guide

## 1. Prerequisites

- **Docker & Docker Compose** (for full local stack: PostgreSQL 16 + `pgvector >= 0.8.0`, Redis 7.4, MinIO, API, Celery worker, Next.js web)
- **Python 3.12+** (local API tests & tooling)
- **Node.js 22+ / npm** (local frontend tests & build)

## 2. Environment Configuration

Copy `.env.example` to `.env` before starting services:

```bash
cp .env.example .env
```

Key environment variables (matching `apps/api/app/core/config.py`):

| Variable | Purpose |
| :--- | :--- |
| `JWT_SECRET_KEY` | Signing secret for JWT access tokens (minimum 32 characters; replace in non-dev environments) |
| `DATABASE_URL` | Runtime asyncpg DSN using restricted `documind_app` (`NOBYPASSRLS`) role |
| `DATABASE_MIGRATOR_URL` | Alembic migration DSN using `documind_migrator` owner role |
| `REDIS_URL` / `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` | Redis databases for app state, Celery broker, and task results |
| `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_BUCKET_NAME` | Private MinIO / S3 storage settings |
| `NEXT_PUBLIC_API_URL` | API base URL embedded into the Next.js build (`http://localhost:8000/api/v1` locally) |

## 3. Docker Compose Services (`docker-compose.yml`)

| Service | Port(s) | Role & Dependencies |
| :--- | :--- | :--- |
| `postgres` | `5432` | `pgvector/pgvector:0.8.0-pg16`; runs `infra/docker/postgres/init.sql` to create extensions (`vector`, `pg_trgm`, `citext`), verify `pgvector >= 0.8.0`, and provision `documind_migrator`, `documind_index_ops`, and `documind_app` (`NOBYPASSRLS`) |
| `redis` | `6379` | Redis 7.4 with AOF persistence |
| `minio` / `minio-init` | `9000`, `9001` | Private S3-compatible object store; `minio-init` creates `documind-storage` with public access disabled and versioning enabled |
| `api` | `8000` | Runs `alembic upgrade head` (as `documind_migrator`) then starts `uvicorn app.main:app` (as `documind_app`); healthcheck at `GET /health/live` |
| `worker` | — | Celery worker (`app.audit.tasks.celery_app`) starting after `api` is healthy |
| `web` | `3000` | Next.js 15 production server built with `NEXT_PUBLIC_API_URL` |

Start backing services only (for running API/Web natively on host):
```bash
docker compose up -d postgres redis minio minio-init
python scripts/verify_infra.py
```

Start the complete containerized stack:
```bash
docker compose up -d --build
```

## 4. Database Migrations (`apps/api/migrations/`)

Applied in linear order (`0001_baseline` through `0007_audit_outbox_deliveries`):
- `0001_baseline`: Extensions + `pgvector >= 0.8.0` guard
- `0002_users_auth`: `users`, `refresh_tokens`
- `0003_organizations_rls`: `organizations`, `organization_memberships` + RLS
- `0004_rbac_permissions`: `permissions`, `roles`, `role_permissions` + `roles` RLS
- `0005_workspaces_memberships`: `workspaces`, `workspace_memberships`, composite FKs, `enforce_workspace_membership_role_scope()` trigger + RLS
- `0006_invitations`: `invitations` + RLS
- `0007_audit_outbox_deliveries`: `audit_logs` (insert-only for `documind_app`), `outbox_events`, `processed_events`, `external_deliveries` (`ON DELETE SET NULL (outbox_event_id)`) + RLS

Run migrations manually:
```bash
cd apps/api
alembic upgrade head
```

## 5. Testing & Quality Checks

### Backend (`apps/api/`)
```bash
cd apps/api
ruff check app tests
mypy app
pytest tests/unit -v
```

Run live PostgreSQL integration tests (requires running `postgres` initialized with `init.sql` and migrated with `alembic upgrade head`):
```bash
cd apps/api
TEST_DATABASE_URL=postgresql+asyncpg://documind_app:documind_app_dev@localhost:5432/documind pytest tests/integration -v
```

### Frontend (`apps/web/`)
```bash
cd apps/web
npm run lint
npm run typecheck
npm test
npm run build
```
