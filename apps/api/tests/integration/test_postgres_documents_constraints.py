"""PostgreSQL 16 integration tests for collections, document versions, triggers, FKs, and RLS."""

from __future__ import annotations

import os
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.auth.models import User
from app.core.database import set_tenant_context
from app.core.models import uuid7
from app.core.security import hash_password
from app.documents.models import (
    Collection,
    ContentArtifact,
    Document,
    DocumentCollection,
    DocumentVersion,
)
from app.ingestion.models import IngestionJob
from app.tenancy.models import Organization
from app.workspaces.models import Workspace

TEST_DB_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_DB_URL,
    reason="TEST_DATABASE_URL not set; PostgreSQL integration tests run against Postgres/Docker.",
)


async def test_postgres_document_constraints_immutability_and_rls() -> None:
    assert TEST_DB_URL is not None
    engine = create_async_engine(TEST_DB_URL)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    org_a, org_b = uuid7(), uuid7()
    user_a = uuid7()
    ws_a1, ws_a2, ws_b1 = uuid7(), uuid7(), uuid7()
    doc_a1, doc_a2 = uuid7(), uuid7()
    ver_a1 = uuid7()
    col_ws2 = uuid7()
    art_a1 = uuid7()

    try:
        # Global setup: users + two organizations
        async with factory() as session, session.begin():
            session.add(
                User(
                    id=user_a,
                    email=f"doc-int-{user_a.hex[:6]}@a.io",
                    password_hash=hash_password("Pass!123456"),
                    full_name="Doc Integrator",
                )
            )
            session.add_all(
                [
                    Organization(id=org_a, name="DocOrgA", slug=f"doa-{org_a.hex[:6]}"),
                    Organization(id=org_b, name="DocOrgB", slug=f"dob-{org_b.hex[:6]}"),
                ]
            )
            await session.flush()

            await set_tenant_context(session, org_a)
            session.add_all(
                [
                    Workspace(
                        id=ws_a1, organization_id=org_a, name="WS1", slug=f"ws1-{ws_a1.hex[:6]}"
                    ),
                    Workspace(
                        id=ws_a2, organization_id=org_a, name="WS2", slug=f"ws2-{ws_a2.hex[:6]}"
                    ),
                ]
            )
            await session.flush()

            col_root = Collection(
                id=uuid7(),
                organization_id=org_a,
                workspace_id=ws_a1,
                parent_id=None,
                name="Policies",
            )
            col_ws2_obj = Collection(
                id=col_ws2,
                organization_id=org_a,
                workspace_id=ws_a2,
                parent_id=None,
                name="OtherWS",
            )
            doc1 = Document(
                id=doc_a1,
                organization_id=org_a,
                workspace_id=ws_a1,
                title="Handbook",
                slug=f"handbook-{doc_a1.hex[:6]}",
                doc_type="pdf",
                created_by=user_a,
            )
            doc2 = Document(
                id=doc_a2,
                organization_id=org_a,
                workspace_id=ws_a2,
                title="OtherDoc",
                slug=f"other-{doc_a2.hex[:6]}",
                doc_type="txt",
                created_by=user_a,
            )
            session.add_all([col_root, col_ws2_obj, doc1, doc2])
            await session.flush()

            ver1 = DocumentVersion(
                id=ver_a1,
                organization_id=org_a,
                workspace_id=ws_a1,
                document_id=doc_a1,
                version_number=1,
                storage_key=f"vault/{org_a}/{ws_a1}/{doc_a1}/v1/handbook.pdf",
                filename="handbook.pdf",
                mime_type="application/pdf",
                file_size_bytes=2048,
                sha256_hash="a" * 64,
                lifecycle_status="PROCESSING",
                uploaded_by=user_a,
            )
            session.add(ver1)
            await session.flush()

            artifact = ContentArtifact(
                id=art_a1,
                organization_id=org_a,
                workspace_id=ws_a1,
                document_id=doc_a1,
                document_version_id=ver_a1,
                extractor_name="pdfplumber",
                extractor_version="0.11.0",
                content_sha256="b" * 64,
                extracted_text="Sample handbook text",
                blocks_json=[{"block_index": 0, "block_type": "paragraph", "text": "Sample"}],
                page_count=1,
            )
            job = IngestionJob(
                organization_id=org_a,
                workspace_id=ws_a1,
                document_id=doc_a1,
                document_version_id=ver_a1,
                idempotency_key=f"ing:{ver_a1}",
                queue_name="ingestion_heavy",
                status="completed",
            )
            session.add_all([artifact, job])
            await session.flush()

            ver1.extracted_artifact_id = art_a1
            ver1.lifecycle_status = "DRAFT"
            await session.flush()

        # 1. Verify collections root NULLS NOT DISTINCT uniqueness rejects duplicate root name
        with pytest.raises(IntegrityError):
            async with factory() as session, session.begin():
                await set_tenant_context(session, org_a)
                session.add(
                    Collection(
                        id=uuid7(),
                        organization_id=org_a,
                        workspace_id=ws_a1,
                        parent_id=None,
                        name="Policies",
                    )
                )
                await session.flush()

        # 2. Verify document_collections composite FK rejects cross-workspace linkage
        with pytest.raises(IntegrityError):
            async with factory() as session, session.begin():
                await set_tenant_context(session, org_a)
                session.add(
                    DocumentCollection(
                        organization_id=org_a,
                        workspace_id=ws_a1,
                        document_id=doc_a1,
                        collection_id=col_ws2,
                    )
                )
                await session.flush()

        # 3. Verify document_versions immutability trigger rejects content mutation once DRAFT
        with pytest.raises(DBAPIError):
            async with factory() as session, session.begin():
                await set_tenant_context(session, org_a)
                await session.execute(
                    text(
                        "UPDATE document_versions SET sha256_hash = :h WHERE id = :id"
                    ),
                    {"h": "f" * 64, "id": ver_a1},
                )

        # Trigger still permits lifecycle_status transitions (DRAFT -> PUBLISHED)
        async with factory() as session, session.begin():
            await set_tenant_context(session, org_a)
            await session.execute(
                text(
                    "UPDATE document_versions SET lifecycle_status = 'PUBLISHED' WHERE id = :id"
                ),
                {"id": ver_a1},
            )

        # 4. Verify ingestion_jobs composite FK rejects mismatched document_id / workspace_id
        with pytest.raises(IntegrityError):
            async with factory() as session, session.begin():
                await set_tenant_context(session, org_a)
                session.add(
                    IngestionJob(
                        organization_id=org_a,
                        workspace_id=ws_a1,
                        document_id=doc_a2,  # Wrong doc/ws pair for ver_a1
                        document_version_id=ver_a1,
                        idempotency_key=f"bad:{ver_a1}",
                        queue_name="ingestion_fast",
                        status="queued",
                    )
                )
                await session.flush()

        # 5. Verify fail-closed RLS (no tenant context -> 0 rows) and org_b isolation
        for tbl in (
            "collections",
            "documents",
            "document_versions",
            "content_artifacts",
            "ingestion_jobs",
        ):
            async with factory() as session, session.begin():
                cnt_unset: int = (
                    await session.execute(text(f"SELECT COUNT(*) FROM {tbl}"))
                ).scalar_one()
                assert cnt_unset == 0

            async with factory() as session, session.begin():
                await set_tenant_context(session, org_b)
                if tbl == "collections":
                    session.add(
                        Workspace(
                            id=ws_b1,
                            organization_id=org_b,
                            name="WSB",
                            slug=f"wsb-{ws_b1.hex[:6]}",
                        )
                    )
                    await session.flush()
                res = await session.execute(text(f"SELECT organization_id FROM {tbl}"))
                raw_rows: list[object] = list(res.scalars().all())
                assert all(UUID(str(r)) == org_b for r in raw_rows)
                assert org_a not in [UUID(str(r)) for r in raw_rows]
    finally:
        await engine.dispose()
