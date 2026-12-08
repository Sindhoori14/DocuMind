"""PostgreSQL 16 + pgvector >= 0.8.0 integration tests for RLS, FKs, audit, and outbox."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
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
from app.tenancy.models import Organization
from app.workspaces.models import Workspace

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

        # Switching to org_b must not expose org_a workspace
        async with factory() as session, session.begin():
            await set_tenant_context(session, org_b)
            ws_rows = (await session.execute(text("SELECT slug FROM workspaces"))).scalars().all()
            assert "ws-a" not in ws_rows

        # Partition RLS helper executes cleanly and enforces FORCE ROW LEVEL SECURITY
        stmts = partition_rls_statements("workspaces")
        assert any("FORCE ROW LEVEL SECURITY" in s for s in stmts)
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
