"""Unit tests for Celery queue routing and idempotent ingestion job state machine."""

from __future__ import annotations

from uuid import UUID

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.documents.models import Document, DocumentVersion
from app.ingestion.celery_config import (
    HEAVY_FILE_THRESHOLD_BYTES,
    INGESTION_FAST_QUEUE,
    INGESTION_HEAVY_QUEUE,
    select_queue_for_doc,
)
from app.ingestion.job_runner import (
    begin_ingestion_job,
    complete_ingestion_job,
    fail_ingestion_job,
)
from app.ingestion.models import IngestionJob


def test_queue_routing_selection() -> None:
    assert select_queue_for_doc(doc_type="pdf", file_size_bytes=1024) == INGESTION_HEAVY_QUEUE
    assert (
        select_queue_for_doc(doc_type="txt", file_size_bytes=HEAVY_FILE_THRESHOLD_BYTES)
        == INGESTION_HEAVY_QUEUE
    )
    assert select_queue_for_doc(doc_type="docx", file_size_bytes=4096) == INGESTION_FAST_QUEUE


async def test_ingestion_job_state_machine_idempotency_and_retry(
    api_client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "job-runner@acme.io",
            "password": "StrongPassword!123",
            "full_name": "Runner Owner",
            "organization_name": "Runner Org",
        },
    )
    token = reg.json()["access_token"]
    org_id = UUID(reg.json()["user"]["active_organization"]["id"])
    owner_id = UUID(reg.json()["user"]["id"])
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": str(org_id)}
    ws = (
        await api_client.post("/api/v1/workspaces", headers=headers, json={"name": "Worker WS"})
    ).json()
    ws_id = UUID(ws["id"])

    async with db_session_factory() as session, session.begin():
        doc = Document(
            organization_id=org_id,
            workspace_id=ws_id,
            title="Report",
            slug="report-txt",
            doc_type="txt",
            created_by=owner_id,
        )
        session.add(doc)
        await session.flush()
        ver = DocumentVersion(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc.id,
            version_number=1,
            storage_key=f"vault/{org_id}/{ws_id}/{doc.id}/v1/report.txt",
            filename="report.txt",
            mime_type="text/plain",
            file_size_bytes=256,
            sha256_hash="d" * 64,
            lifecycle_status="QUARANTINED",
            uploaded_by=owner_id,
        )
        session.add(ver)
        await session.flush()
        job = IngestionJob(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc.id,
            document_version_id=ver.id,
            idempotency_key=f"job:{ver.id}",
            queue_name=INGESTION_FAST_QUEUE,
            status="queued",
        )
        session.add(job)
        await session.flush()
        job_id = job.id

        started = await begin_ingestion_job(session, organization_id=org_id, job_id=job_id)
        assert started is not None
        j, v = started
        assert j.status == "running"
        assert j.attempts == 1
        assert v.lifecycle_status == "PROCESSING"

        # Fail attempt 1
        await fail_ingestion_job(
            session,
            job=j,
            version=v,
            error_code="TRANSIENT_IO",
            error_message="Temporary timeout",
        )
        assert j.status == "failed"
        assert v.lifecycle_status == "FAILED"

        # Retry succeeds -> DRAFT
        retried = await begin_ingestion_job(session, organization_id=org_id, job_id=job_id)
        assert retried is not None
        j2, v2 = retried
        assert j2.attempts == 2
        assert v2.lifecycle_status == "PROCESSING"

        await complete_ingestion_job(session, job=j2, version=v2, page_count=1)
        assert j2.status == "completed"
        assert v2.lifecycle_status == "DRAFT"
        assert v2.page_count == 1

        # Re-running completed job is an idempotent no-op
        noop = await begin_ingestion_job(session, organization_id=org_id, job_id=job_id)
        assert noop is None
