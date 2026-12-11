"""PostgreSQL 16 + pgvector >= 0.8.0 integration tests for RLS, FKs, triggers, and outbox."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.audit.outbox import (
    create_external_delivery,
    enqueue_outbox_event,
    mark_outbox_published,
    purge_published_outbox_events,
)
from app.audit.service import record_audit_event
from app.auth.models import User
from app.core.database import set_tenant_context
from app.core.models import uuid7
from app.core.rls import partition_rls_statements
from app.core.security import hash_password
from app.rbac.models import Role
from app.tenancy.models import Organization, OrganizationMembership
from app.workspaces.models import Workspace, WorkspaceMembership

TEST_DB_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_DB_URL,
    reason="TEST_DATABASE_URL not set; PostgreSQL integration tests run against Postgres/Docker.",
)


async def test_postgres_rls_fail_closed_org_switching_and_rollback() -> None:
    assert TEST_DB_URL is not None
    engine = create_async_engine(TEST_DB_URL)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    org_a, org_b = uuid7(), uuid7()
    user_a = uuid7()
    try:
        # Verify application role cannot bypass RLS
        async with factory() as session, session.begin():
            bypass = (
                await session.execute(
                    text("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user")
                )
            ).scalar_one()
            assert bypass is False

        # Missing tenant context must fail closed (zero rows visible)
        async with factory() as session, session.begin():
            rows = (await session.execute(text("SELECT id FROM workspaces"))).scalars().all()
            assert rows == []

        # Create orgs & verify isolation
        async with factory() as session, session.begin():
            session.add(
                User(
                    id=user_a,
                    email=f"u-{user_a.hex[:6]}@a.io",
                    password_hash=hash_password("Pass!123456"),
                    full_name="A",
                )
            )
            session.add(Organization(id=org_a, name="A", slug=f"a-{org_a.hex[:6]}"))
            session.add(Organization(id=org_b, name="B", slug=f"b-{org_b.hex[:6]}"))
            await session.flush()

            await set_tenant_context(session, org_a)
            session.add(Workspace(id=uuid7(), organization_id=org_a, name="WS-A", slug="ws-a"))
            await session.flush()

        # Verify explicit rollback clears transaction-scoped tenant context
        async with factory() as session:
            tx = await session.begin()
            await set_tenant_context(session, org_a)
            await tx.rollback()

        async with factory() as session, session.begin():
            current_setting_val = (
                await session.execute(
                    text("SELECT NULLIF(current_setting('app.current_org_id', true), '')")
                )
            ).scalar_one()
            assert current_setting_val is None

        # Switching to org_b must not expose org_a workspace
        async with factory() as session, session.begin():
            await set_tenant_context(session, org_b)
            ws_rows = (await session.execute(text("SELECT slug FROM workspaces"))).scalars().all()
            assert "ws-a" not in ws_rows

        # Partition RLS helper generates FORCE ROW LEVEL SECURITY
        stmts = partition_rls_statements("workspaces")
        assert any("FORCE ROW LEVEL SECURITY" in s for s in stmts)
    finally:
        await engine.dispose()


async def test_workspace_membership_composite_fk_and_role_scope_trigger() -> None:
    """Verify fk_ws_member_org_user and enforce_workspace_membership_role_scope() in Postgres."""
    assert TEST_DB_URL is not None
    engine = create_async_engine(TEST_DB_URL)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    org_a, org_b = uuid7(), uuid7()
    ws_a = uuid7()
    user_a, user_b = uuid7(), uuid7()
    org_role_a = uuid7()
    ws_role_a = uuid7()
    ws_role_b = uuid7()

    try:
        async with factory() as session, session.begin():
            session.add(
                User(
                    id=user_a,
                    email=f"wsa-{user_a.hex[:6]}@a.io",
                    password_hash=hash_password("Pass!123456"),
                    full_name="User A",
                )
            )
            session.add(
                User(
                    id=user_b,
                    email=f"wsb-{user_b.hex[:6]}@b.io",
                    password_hash=hash_password("Pass!123456"),
                    full_name="User B",
                )
            )
            session.add(Organization(id=org_a, name="OrgA", slug=f"orga-{org_a.hex[:6]}"))
            session.add(Organization(id=org_b, name="OrgB", slug=f"orgb-{org_b.hex[:6]}"))
            await session.flush()

            # Seed org_a membership, workspace, and roles
            await set_tenant_context(session, org_a)
            session.add(
                OrganizationMembership(
                    id=uuid7(),
                    organization_id=org_a,
                    user_id=user_a,
                    org_role="member",
                    status="active",
                )
            )
            session.add(Workspace(id=ws_a, organization_id=org_a, name="WS A", slug="ws-fk-a"))
            session.add(
                Role(
                    id=org_role_a,
                    organization_id=org_a,
                    name="custom_org_role",
                    scope="org",
                    is_system=False,
                )
            )
            session.add(
                Role(
                    id=ws_role_a,
                    organization_id=org_a,
                    name="custom_ws_role_a",
                    scope="workspace",
                    is_system=False,
                )
            )
            await session.flush()

            # Seed org_b membership and workspace-scoped role owned by org_b
            await set_tenant_context(session, org_b)
            session.add(
                OrganizationMembership(
                    id=uuid7(),
                    organization_id=org_b,
                    user_id=user_b,
                    org_role="member",
                    status="active",
                )
            )
            session.add(
                Role(
                    id=ws_role_b,
                    organization_id=org_b,
                    name="custom_ws_role_b",
                    scope="workspace",
                    is_system=False,
                )
            )
            await session.flush()

        # 1. fk_ws_member_org_user blocks adding user_b (org_b member) to org_a workspace
        with pytest.raises(IntegrityError) as fk_exc:
            async with factory() as session, session.begin():
                await set_tenant_context(session, org_a)
                session.add(
                    WorkspaceMembership(
                        id=uuid7(),
                        organization_id=org_a,
                        workspace_id=ws_a,
                        user_id=user_b,
                        role_id=ws_role_a,
                    )
                )
                await session.flush()
        assert "fk_ws_member_org_user" in str(fk_exc.value)

        # 2. enforce_workspace_membership_role_scope() rejects org-scoped role
        with pytest.raises(DBAPIError) as scope_exc:
            async with factory() as session, session.begin():
                await set_tenant_context(session, org_a)
                session.add(
                    WorkspaceMembership(
                        id=uuid7(),
                        organization_id=org_a,
                        workspace_id=ws_a,
                        user_id=user_a,
                        role_id=org_role_a,
                    )
                )
                await session.flush()
        assert "workspace scope" in str(scope_exc.value)

        # 3. Cross-organization role assignment rejected by RLS/trigger
        with pytest.raises(DBAPIError) as cross_role_exc:
            async with factory() as session, session.begin():
                await set_tenant_context(session, org_a)
                session.add(
                    WorkspaceMembership(
                        id=uuid7(),
                        organization_id=org_a,
                        workspace_id=ws_a,
                        user_id=user_a,
                        role_id=ws_role_b,
                    )
                )
                await session.flush()
        err_msg = str(cross_role_exc.value)
        assert "different organization" in err_msg or "does not exist" in err_msg

        # 4. Valid workspace membership with org_a workspace role succeeds
        async with factory() as session, session.begin():
            await set_tenant_context(session, org_a)
            session.add(
                WorkspaceMembership(
                    id=uuid7(),
                    organization_id=org_a,
                    workspace_id=ws_a,
                    user_id=user_a,
                    role_id=ws_role_a,
                )
            )
            await session.flush()
    finally:
        await engine.dispose()


async def test_audit_log_immutability_and_outbox_delivery_survival() -> None:
    assert TEST_DB_URL is not None
    engine = create_async_engine(TEST_DB_URL)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    org_id = uuid7()
    try:
        async with factory() as session, session.begin():
            session.add(Organization(id=org_id, name="AuditOrg", slug=f"aud-{org_id.hex[:6]}"))
            await session.flush()
            await set_tenant_context(session, org_id)
            log = await record_audit_event(
                session,
                organization_id=org_id,
                actor_id=None,
                action="org.bootstrapped",
            )
            ev = await enqueue_outbox_event(
                session,
                organization_id=org_id,
                aggregate_type="organization",
                aggregate_id=org_id,
                event_type="org.created",
                payload={},
            )
            await create_external_delivery(
                session,
                outbox_event=ev,
                channel="webhook",
                destination_id=uuid7(),
            )
            await mark_outbox_published(session, ev)
            ev.published_at = datetime.now(UTC) - timedelta(days=20)
            log_id, ev_id = log.id, ev.id

        # documind_app must be blocked from updating/deleting audit_logs
        with pytest.raises(ProgrammingError):
            async with factory() as session, session.begin():
                await set_tenant_context(session, org_id)
                await session.execute(
                    text("DELETE FROM audit_logs WHERE id = :id"),
                    {"id": log_id},
                )

        # Purging outbox_events preserves external_deliveries via ON DELETE SET NULL
        async with factory() as session, session.begin():
            await set_tenant_context(session, org_id)
            await purge_published_outbox_events(session, older_than_days=14)
            deliv = (
                await session.execute(
                    text(
                        "SELECT outbox_event_id, source_outbox_event_id "
                        "FROM external_deliveries WHERE source_outbox_event_id = :id"
                    ),
                    {"id": ev_id},
                )
            ).first()
            assert deliv is not None
            assert deliv[0] is None
            assert deliv[1] == ev_id
    finally:
        await engine.dispose()
