"""Unit tests for IngestionJob model and idempotency key constraints."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.models import User
from app.core.security import hash_password
from app.documents.models import Document, DocumentVersion
from app.ingestion.models import IngestionJob
from app.tenancy.models import Organization
from app.workspaces.models import Workspace


async def test_ingestion_job_idempotency_key_uniqueness(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    org_id, ws_id, user_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with db_session_factory() as session, session.begin():
        session.add(
            User(
                id=user_id,
                email=f"job-{user_id.hex[:6]}@corp.io",
                password_hash=hash_password("StrongPass!123"),
                full_name="Job User",
            )
        )
        session.add(Organization(id=org_id, name="JobOrg", slug=f"job-{org_id.hex[:6]}"))
        await session.flush()
        session.add(Workspace(id=ws_id, organization_id=org_id, name="Ops", slug="ops"))
        await session.flush()

        doc = Document(
            organization_id=org_id,
            workspace_id=ws_id,
            title="Policy",
            slug="policy",
            doc_type="pdf",
            created_by=user_id,
        )
        session.add(doc)
        await session.flush()

        ver = DocumentVersion(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc.id,
            version_number=1,
            storage_key=f"vault/{org_id}/{ws_id}/{doc.id}/v1/doc",
            filename="policy.pdf",
            mime_type="application/pdf",
            file_size_bytes=512,
            sha256_hash="b" * 64,
            lifecycle_status="QUARANTINED",
            uploaded_by=user_id,
        )
        session.add(ver)
        await session.flush()

        job1 = IngestionJob(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc.id,
            document_version_id=ver.id,
            idempotency_key=f"ingest:{ver.id}:1",
            queue_name="ingestion_fast",
            status="queued",
        )
        session.add(job1)
        await session.flush()

        with pytest.raises(IntegrityError):
            session.add(
                IngestionJob(
                    organization_id=org_id,
                    workspace_id=ws_id,
                    document_id=doc.id,
                    document_version_id=ver.id,
                    idempotency_key=f"ingest:{ver.id}:1",
                    queue_name="ingestion_fast",
                    status="queued",
                )
            )
            await session.flush()
