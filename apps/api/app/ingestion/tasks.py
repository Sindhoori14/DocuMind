"""Tenant-aware Celery ingestion tasks with isolated temp storage cleanup."""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.outbox import enqueue_outbox_event
from app.audit.service import record_audit_event
from app.audit.tasks import celery_app
from app.core.database import tenant_transaction
from app.core.exceptions import DocuMindError
from app.core.storage import ObjectStorageClient, get_storage_client
from app.documents.models import DocumentVersion
from app.ingestion.job_runner import (
    begin_ingestion_job,
    complete_ingestion_job,
    fail_ingestion_job,
)

ExtractionCallback = Callable[
    [AsyncSession, DocumentVersion, bytes, Path], Awaitable[tuple[int | None, UUID | None]]
]


async def _default_extract(
    _session: AsyncSession,
    version: DocumentVersion,
    _raw_bytes: bytes,
    _work_dir: Path,
) -> tuple[int | None, UUID | None]:
    return version.page_count, version.extracted_artifact_id


async def run_ingestion_job_in_tenant_tx(
    *,
    organization_id: UUID,
    job_id: UUID,
    version_id: UUID,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    storage: ObjectStorageClient | None = None,
    extract_fn: ExtractionCallback | None = None,
) -> dict[str, Any]:
    """Execute an ingestion job inside an explicit RLS-scoped transaction."""
    storage_client = storage or get_storage_client()
    extractor = extract_fn or _default_extract
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"documind-ing-{job_id.hex[:8]}-"))
    try:
        try:
            async with tenant_transaction(
                organization_id, session_factory=session_factory
            ) as session:
                started = await begin_ingestion_job(
                    session, organization_id=organization_id, job_id=job_id
                )
                if started is None:
                    return {"status": "already_completed", "job_id": str(job_id)}

                job, ver = started
                if (
                    ver.id != version_id
                    or ver.organization_id != organization_id
                    or job.organization_id != organization_id
                ):
                    raise DocuMindError(
                        status_code=409,
                        code="TENANT_JOB_MISMATCH",
                        message="Ingestion payload does not match tenant-owned version.",
                    )
                if not ver.storage_key.startswith("vault/"):
                    raise DocuMindError(
                        status_code=409,
                        code="DOCUMENT_NOT_IN_VAULT",
                        message="Worker refuses to parse non-vault object.",
                    )

                raw_bytes = storage_client.read_object_bytes(ver.storage_key)
                page_count, artifact_id = await extractor(session, ver, raw_bytes, tmp_dir)

                await complete_ingestion_job(
                    session,
                    job=job,
                    version=ver,
                    page_count=page_count,
                    extracted_artifact_id=artifact_id,
                )
                await record_audit_event(
                    session,
                    organization_id=organization_id,
                    actor_id=None,
                    action="document.ingestion_completed",
                    resource_type="document_version",
                    resource_id=ver.id,
                    details={
                        "document_id": str(ver.document_id),
                        "job_id": str(job.id),
                        "page_count": page_count,
                    },
                )
                await enqueue_outbox_event(
                    session,
                    organization_id=organization_id,
                    aggregate_type="document_version",
                    aggregate_id=ver.id,
                    event_type="document.ingested",
                    payload={
                        "document_id": str(ver.document_id),
                        "workspace_id": str(ver.workspace_id),
                        "version_id": str(ver.id),
                        "job_id": str(job.id),
                    },
                    idempotency_key=f"document.ingested:{ver.id}:{job.attempts}",
                )
                return {
                    "status": "completed",
                    "job_id": str(job.id),
                    "version_id": str(ver.id),
                    "page_count": page_count,
                }
        except DocuMindError as exc:
            async with tenant_transaction(
                organization_id, session_factory=session_factory
            ) as err_s:
                started_err = None
                if exc.code not in {"INGESTION_JOB_NOT_FOUND", "DOCUMENT_VERSION_NOT_FOUND"}:
                    from sqlalchemy import select

                    from app.ingestion.models import IngestionJob

                    j_err = (
                        await err_s.execute(
                            select(IngestionJob).where(
                                IngestionJob.id == job_id,
                                IngestionJob.organization_id == organization_id,
                            )
                        )
                    ).scalar_one_or_none()
                    v_err = (
                        await err_s.execute(
                            select(DocumentVersion).where(
                                DocumentVersion.id == version_id,
                                DocumentVersion.organization_id == organization_id,
                            )
                        )
                    ).scalar_one_or_none()
                    if j_err is not None and j_err.status in {"queued", "running"}:
                        await fail_ingestion_job(
                            err_s,
                            job=j_err,
                            version=v_err,
                            error_code=exc.code,
                            error_message=exc.message,
                        )
                        started_err = True
                _ = started_err
            raise
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@celery_app.task(name="documind.ingestion.process_fast")  # type: ignore[untyped-decorator]
def process_document_fast(organization_id: str, job_id: str, version_id: str) -> dict[str, Any]:
    """Celery task for lightweight text/office document ingestion."""
    return asyncio.run(
        run_ingestion_job_in_tenant_tx(
            organization_id=UUID(organization_id),
            job_id=UUID(job_id),
            version_id=UUID(version_id),
        )
    )


@celery_app.task(name="documind.ingestion.process_heavy")  # type: ignore[untyped-decorator]
def process_document_heavy(organization_id: str, job_id: str, version_id: str) -> dict[str, Any]:
    """Celery task for PDF and large-document ingestion."""
    return asyncio.run(
        run_ingestion_job_in_tenant_tx(
            organization_id=UUID(organization_id),
            job_id=UUID(job_id),
            version_id=UUID(version_id),
        )
    )
