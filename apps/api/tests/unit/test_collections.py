"""Unit tests for workspace collections hierarchy, cycle prevention, and uniqueness."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import DocuMindError
from app.documents.collections_service import (
    CollectionCreate,
    CollectionUpdate,
    create_collection,
    list_collections,
    update_collection,
)
from app.tenancy.models import Organization
from app.workspaces.models import Workspace


async def test_collection_root_uniqueness_and_cycle_prevention(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    org_id, ws_id = uuid.uuid4(), uuid.uuid4()
    async with db_session_factory() as session, session.begin():
        session.add(Organization(id=org_id, name="ColOrg", slug=f"col-{org_id.hex[:6]}"))
        await session.flush()
        session.add(Workspace(id=ws_id, organization_id=org_id, name="Legal", slug="legal"))
        await session.flush()

        root = await create_collection(
            session,
            organization_id=org_id,
            workspace_id=ws_id,
            payload=CollectionCreate(name="Policies"),
        )
        # Duplicate root name rejected
        with pytest.raises(DocuMindError) as dup_exc:
            await create_collection(
                session,
                organization_id=org_id,
                workspace_id=ws_id,
                payload=CollectionCreate(name="Policies"),
            )
        assert dup_exc.value.status_code == 409

        child = await create_collection(
            session,
            organization_id=org_id,
            workspace_id=ws_id,
            payload=CollectionCreate(name="HR", parent_id=root.id),
        )
        # Assigning child as parent of root must be blocked (cycle)
        with pytest.raises(DocuMindError) as cyc_exc:
            await update_collection(
                session,
                organization_id=org_id,
                workspace_id=ws_id,
                collection_id=root.id,
                payload=CollectionUpdate(parent_id=child.id),
            )
        assert cyc_exc.value.code == "COLLECTION_CYCLE_DETECTED"

        items = await list_collections(session, organization_id=org_id, workspace_id=ws_id)
        assert [c.name for c in items] == ["HR", "Policies"]
