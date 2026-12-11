"""Shared pytest fixtures for fast deterministic unit/API tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.audit.models import AuditLog, ExternalDelivery, OutboxEvent, ProcessedEvent  # noqa: F401
from app.auth.models import RefreshToken, User  # noqa: F401
from app.core.database import get_db_session
from app.core.models import Base
from app.documents.models import (  # noqa: F401
    Collection,
    ContentArtifact,
    Document,
    DocumentCollection,
    DocumentVersion,
)
from app.ingestion.models import IngestionJob  # noqa: F401
from app.main import create_app
from app.rbac.models import Permission, Role, RolePermission  # noqa: F401
from app.rbac.service import seed_system_rbac
from app.tenancy.models import Organization, OrganizationMembership  # noqa: F401
from app.users.models import Invitation  # noqa: F401
from app.workspaces.models import Workspace, WorkspaceMembership  # noqa: F401


@pytest.fixture
async def db_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    async with factory() as session, session.begin():
        await seed_system_rbac(session)

    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def api_client(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    app = create_app()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with db_session_factory() as session, session.begin():
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
