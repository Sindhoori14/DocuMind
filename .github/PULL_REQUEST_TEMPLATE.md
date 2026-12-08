## Summary
<!-- Concise explanation of the change and linked issue: Closes # -->

## Architecture & Database Impact
- [ ] New or modified Alembic migrations tested up & down
- [ ] Concurrent index migrations isolated in `op.get_context().autocommit_block()` (if applicable)

## Security & Tenant-Isolation Checklist
- [ ] All tenant-owned queries execute inside an explicit transaction with `set_tenant_context`
- [ ] RLS (`FORCE ROW LEVEL SECURITY`) and composite foreign keys verified
- [ ] Server-side RBAC enforcement verified independently of frontend `RoleGate`
- [ ] No secrets, tokens, or raw PII logged or committed

## Test Evidence
- [ ] Backend unit & integration tests pass
- [ ] Frontend lint, typecheck & Vitest tests pass
