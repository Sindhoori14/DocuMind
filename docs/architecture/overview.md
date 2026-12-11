# DocuMind Architecture Overview (v2.4 — Implemented Baseline)

DocuMind is structured as a **multi-tenant modular monolith** separating HTTP API handling from asynchronous Celery workers while sharing one Python domain codebase under `apps/api/app/`.

## Implemented Backend Modules (`apps/api/app/`)

| Module | Responsibilities | Key Tables / Artifacts |
| :--- | :--- | :--- |
| `core` | Typed settings (`config.py`), async SQLAlchemy + `set_tenant_context` (`database.py`), UUIDv7 (`models.py`), RLS & HNSW expression helpers (`rls.py`), Argon2id/JWT/CSRF (`security.py`), S3/MinIO client (`storage.py`), JSON logging, standardized error envelopes | — |
| `health` | Liveness (`/health/live`) and readiness (`/health/ready`) probes | — |
| `auth` | Registration, login, JWT `auth_epoch` verification, rotating refresh tokens with family revocation, double-submit CSRF protection | `users`, `refresh_tokens` |
| `tenancy` | Multi-tenant organizations, memberships, synchronous `org_perm_epoch` updates, fail-closed RLS policies | `organizations`, `organization_memberships` |
| `rbac` | Dual-tier (`org` / `workspace`) system and custom roles, permission seeding, `require_org_permission` & `require_workspace_permission`, synchronous epoch bumps on `role_permissions` edits | `roles`, `permissions`, `role_permissions` |
| `workspaces` | Workspace CRUD, composite FK membership enforcement (`fk_ws_member_org_user`, `fk_ws_member_workspace`), DB role-scope trigger (`enforce_workspace_membership_role_scope`), `perm_epoch` & `manifest_epoch` | `workspaces`, `workspace_memberships` |
| `users` | User profile (`/users/me`) and single-use hashed organization invitations (`/organizations/current/invitations`, `/invitations/accept`) | `invitations` |
| `audit` | Append-only `audit_logs` (zero raw PII; `UPDATE`/`DELETE`/`TRUNCATE` revoked from `documind_app`), crash-safe transactional outbox with 60s leases (`FOR UPDATE SKIP LOCKED`), `processed_events` deduplication, Celery relay (`relay_outbox_sweep`), and `external_deliveries` surviving 14-day outbox pruning via PG16 `ON DELETE SET NULL (outbox_event_id)` | `audit_logs`, `outbox_events`, `processed_events`, `external_deliveries` |

## Implemented Frontend Architecture (`apps/web/`)

- **Routes (`app/`):** `/` (landing), `/login`, `/register`, `/accept-invite`, `/dashboard`, `/settings/organization`, `/settings/profile`.
- **State & Networking:**
  - `stores/auth-store.ts` (`useAuthStore`): in-memory JWT access token, active user, active organization ID.
  - `stores/workspace-store.ts` (`useWorkspaceStore`): active workspace and sidebar state.
  - `lib/api-client.ts` (`apiFetch`): attaches `Authorization`, `X-Organization-ID`, `X-CSRF-Token`, and performs single-flight `/auth/refresh` retry on `401`.
  - `components/auth/role-gate.tsx` (`RoleGate`): UX-only visibility gate paired with authoritative server-side RBAC.

## Core Security Boundaries

1. **Tenant Isolation:** Every tenant-owned table enforces `ENABLE` + `FORCE ROW LEVEL SECURITY` under role `documind_app` (`NOSUPERUSER NOBYPASSRLS`) plus composite foreign keys.
2. **Transaction-Scoped Context:** `set_tenant_context(session, org_id)` requires an active transaction and binds `SELECT set_config('app.current_org_id', :org_id, true)`. Missing context fails closed.
3. **Partitioned Vector Safeguards:** Any future vector partitions (`document_embeddings_p_<model>`) must apply `partition_rls_statements(...)` so direct partition queries cannot bypass RLS, and retrieval queries must match `hnsw_index_expression(...)`.
4. **Transactional Outbox & Audit:** Sensitive operations persist `audit_logs` and `outbox_events` atomically inside the business transaction. `external_deliveries` retains delivery audit records independently of operational outbox cleanup.
