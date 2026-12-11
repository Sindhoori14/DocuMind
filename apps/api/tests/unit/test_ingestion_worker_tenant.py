"""Unit tests for tenant-aware worker transactions, fail-closed org checks, and cleanup."""

from __future__ import annotations

from pathlib import Path
from typing import cast
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.models import AuditLog, OutboxEvent
from app.core.exceptions import DocuMindError
from app.core.models import uuid7
from app.core.storage import ObjectStorageClient
from app.documents.models import Document, DocumentVersion
from app.ingestion.models import IngestionJob
from app.ingestion.tasks import run_ingestion_job_in_tenant_tx


class _FakeWorkerStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def read_object_bytes(self, key: str, max_bytes: int | None = None) -> bytes:
        data = self.objects[key]
        return data[:max_bytes] if max_bytes is not None else data


async def test_worker_rejects_cross_tenant_payload_and_cleans_temp_dir(
    api_client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    storage = _FakeWorkerStorage()

    reg_a = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "wk-a@acme.io",
            "password": "StrongPassword!123",
            "full_name": "Worker A",
            "organization_name": "Worker Org A",
        },
    )
    reg_b = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "wk-b@acme.io",
            "password": "StrongPassword!123",
            "full_name": "Worker B",
            "organization_name": "Worker Org B",
        },
    )
    org_a = UUID(reg_a.json()["user"]["active_organization"]["id"])
    org_b = UUID(reg_b.json()["user"]["active_organization"]["id"])
    user_a = UUID(reg_a.json()["user"]["id"])
    headers_a = {
        "Authorization": f"Bearer {reg_a.json()['access_token']}",
        "X-Organization-ID": str(org_a),
    }

    ws = (
        await api_client.post("/api/v1/workspaces", headers=headers_a, json={"name": "Wk Space"})
    ).json()
    ws_id = UUID(ws["id"])

    async with db_session_factory() as session, session.begin():
        doc = Document(
            organization_id=org_a,
            workspace_id=ws_id,
            title="WorkerDoc",
            slug="worker-doc",
            doc_type="txt",
            created_by=user_a,
        )
        session.add(doc)
        await session.flush()
        vault_key = f"vault/{org_a}/{ws_id}/{doc.id}/v1/notes.txt"
        storage.objects[vault_key] = b"Hello enterprise worker"
        ver = DocumentVersion(
            organization_id=org_a,
            workspace_id=ws_id,
            document_id=doc.id,
            version_number=1,
            storage_key=vault_key,
            filename="notes.txt",
            mime_type="text/plain",
            file_size_bytes=23,
            sha256_hash="e" * 64,
            lifecycle_status="QUARANTINED",
            uploaded_by=user_a,
        )
        session.add(ver)
        await session.flush()
        job = IngestionJob(
            organization_id=org_a,
            workspace_id=ws_id,
            document_id=doc.id,
            document_version_id=ver.id,
            idempotency_key=f"wk:{ver.id}",
            queue_name="ingestion_fast",
            status="queued",
        )
        session.add(job)
        await session.flush()
        ver_id = ver.id
        job_id = job.id

    storage_client = cast(ObjectStorageClient, storage)

    # Wrong organization_id must fail closed cleanly
    with pytest.raises(DocuMindError) as exc_wrong_org:
        await run_ingestion_job_in_tenant_tx(
            organization_id=org_b,
            job_id=job_id,
            version_id=ver_id,
            session_factory=db_session_factory,
            storage=storage_client,
        )
    assert exc_wrong_org.value.code == "INGESTION_JOB_NOT_FOUND"

    # Mismatched version_id inside valid org fails closed cleanly
    with pytest.raises(DocuMindError) as exc_wrong_ver:
        await run_ingestion_job_in_tenant_tx(
            organization_id=org_a,
            job_id=job_id,
            version_id=uuid7(),
            session_factory=db_session_factory,
            storage=storage_client,
        )
    assert exc_wrong_ver.value.code == "TENANT_JOB_MISMATCH"

    # Reset job to queued after intentional mismatch fail and verify success + tmp cleanup
    async with db_session_factory() as session, session.begin():
        j = (
            await session.execute(select(IngestionJob).where(IngestionJob.id == job_id))
        ).scalar_one()
        v = (
            await session.execute(select(DocumentVersion).where(DocumentVersion.id == ver_id))
        ).scalar_one()
        j.status = "queued"
        v.lifecycle_status = "QUARANTINED"

    observed_tmp: list[Path] = []

    async def _capture_extract(
        _s: AsyncSession, _v: DocumentVersion, raw: bytes, tmp: Path
    ) -> tuple[int | None, UUID | None]:
        observed_tmp.append(tmp)
        assert tmp.exists()
        assert raw == b"Hello enterprise worker"
        (tmp / "scratch.txt").write_text("temp", encoding="utf-8")
        return 1, None

    res = await run_ingestion_job_in_tenant_tx(
        organization_id=org_a,
        job_id=job_id,
        version_id=ver_id,
        session_factory=db_session_factory,
        storage=storage_client,
        extract_fn=_capture_extract,
    )
    assert res["status"] == "completed"
    assert len(observed_tmp) == 1
    assert not observed_tmp[0].exists()

    async with db_session_factory() as session:
        v_done = (
            await session.execute(select(DocumentVersion).where(DocumentVersion.id == ver_id))
        ).scalar_one()
        assert v_done.lifecycle_status == "DRAFT"
        actions = (
            await session.execute(select(AuditLog.action).where(AuditLog.organization_id == org_a))
        ).scalars().all()
        assert "document.ingestion_completed" in actions
        events = (
            await session.execute(
                select(OutboxEvent.event_type).where(OutboxEvent.organization_id == org_a)
            )
        ).scalars().all()
        assert "document.ingested" in events
