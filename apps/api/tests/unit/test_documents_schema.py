"""Unit tests for Document and DocumentCollection schema constraints."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.models import User
from app.core.security import hash_password
from app.documents.collections_service import CollectionCreate, create_collection
from app.documents.models import Document, DocumentCollection
from app.tenancy.models import Organization
from app.workspaces.models import Workspace


async def test_document_and_collection_association(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    org_id, ws_id, user_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with db_session_factory() as session, session.begin():
        session.add(
            User(
                id=user_id,
                email=f"doc-{user_id.hex[:6]}@corp.io",
                password_hash=hash_password("StrongPass!123"),
                full_name="Author",
            )
        )
        session.add(Organization(id=org_id, name="DocOrg", slug=f"doc-{org_id.hex[:6]}"))
        await session.flush()
        session.add(Workspace(id=ws_id, organization_id=org_id, name="Ops", slug="ops"))
        await session.flush()

        col = await create_collection(
            session,
            organization_id=org_id,
            workspace_id=ws_id,
            payload=CollectionCreate(name="SOPs"),
        )
        doc = Document(
            organization_id=org_id,
            workspace_id=ws_id,
            title="Onboarding Guide",
            slug="onboarding-guide",
            doc_type="pdf",
            created_by=user_id,
        )
        session.add(doc)
        await session.flush()

        session.add(
            DocumentCollection(
                organization_id=org_id,
                workspace_id=ws_id,
                document_id=doc.id,
                collection_id=col.id,
            )
        )
        await session.flush()

        links = (
            await session.execute(
                select(DocumentCollection).where(DocumentCollection.document_id == doc.id)
            )
        ).scalars().all()
        assert len(links) == 1
        assert links[0].collection_id == col.id
