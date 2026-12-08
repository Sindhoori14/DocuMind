# DocuMind Architecture Overview (v2.4)

DocuMind is structured as a **multi-tenant modular monolith** separating API request handling from background workers while sharing one domain codebase under `apps/api/app/`.

## Core Boundaries

1. **Tenant Isolation:** Every tenant-owned record carries `organization_id`. PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY` under a `NOBYPASSRLS` role `documind_app`) combined with composite foreign keys prevents cross-tenant leakage.
2. **Transaction-Scoped Context:** Requests and worker transactions bind `app.current_org_id` exclusively via `SELECT set_config('app.current_org_id', :org_id, true)` inside an explicit transaction.
3. **Partitioned Vector Safeguards:** Any future vector partitions (`document_embeddings_p_<model>`) must explicitly enable and force RLS with `tenant_isolation_policy` so direct partition queries never bypass RLS, and retrieval queries must match the HNSW index expression and operator class.
4. **Transactional Outbox & Audit:** Sensitive operations persist append-only `audit_logs` and atomic `outbox_events` inside the same database transaction. External deliveries (`external_deliveries`) retain audit history independently of operational outbox cleanup.
5. **Versioned Knowledge Truth:** Search and RAG retrieve only `PUBLISHED` document versions by default; unverified answer tokens are buffered server-side until `T_commit` authorization/publication revalidation and persistence succeed.
