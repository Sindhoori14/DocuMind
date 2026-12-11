"""Idempotent ingestion job state machine (queued -> running -> completed | failed)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DocuMindError
from app.documents.lifecycle import validate_version_transition
from app.documents.models import DocumentVersion
from app.ingestion.models import IngestionJob

ALLOWED_JOB_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "failed"}),
    "running": frozenset({"completed", "failed"}),
    "failed": frozenset({"queued", "running"}),
    "completed": frozenset(),
}


def validate_job_transition(current_status: str, next_status: str) -> None:
    """Enforce allowed IngestionJob status transitions."""
    allowed = ALLOWED_JOB_TRANSITIONS.get(current_status, frozenset())
    if next_status not in allowed:
        raise DocuMindError(
            status_code=409,
            code="INVALID_INGESTION_JOB_TRANSITION",
            message=f"IngestionJob transition {current_status} -> {next_status} is not permitted.",
        )


async def begin_ingestion_job(
    session: AsyncSession,
    *,
    organization_id: UUID,
    job_id: UUID,
) -> tuple[IngestionJob, DocumentVersion] | None:
    """Transition job to running idempotently; returns None if already completed."""
    job = (
        await session.execute(
            select(IngestionJob).where(
                IngestionJob.id == job_id,
                IngestionJob.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise DocuMindError(
            status_code=404,
            code="INGESTION_JOB_NOT_FOUND",
            message="Ingestion job not found in organization scope.",
        )

    if job.status == "completed":
        return None

    ver = (
        await session.execute(
            select(DocumentVersion).where(
                DocumentVersion.id == job.document_version_id,
                DocumentVersion.organization_id == organization_id,
                DocumentVersion.document_id == job.document_id,
            )
        )
    ).scalar_one_or_none()
    if ver is None:
        raise DocuMindError(
            status_code=404,
            code="DOCUMENT_VERSION_NOT_FOUND",
            message="Associated document version not found in organization scope.",
        )

    validate_job_transition(job.status, "running")
    job.status = "running"
    job.attempts += 1
    job.started_at = datetime.now(UTC)
    job.error_code = None
    job.error_message = None

    if ver.lifecycle_status != "PROCESSING":
        validate_version_transition(ver.lifecycle_status, "PROCESSING")
        ver.lifecycle_status = "PROCESSING"

    await session.flush()
    return job, ver


async def complete_ingestion_job(
    session: AsyncSession,
    *,
    job: IngestionJob,
    version: DocumentVersion,
    page_count: int | None = None,
    extracted_artifact_id: UUID | None = None,
) -> None:
    """Mark job completed and finalize version content snapshot into DRAFT."""
    validate_job_transition(job.status, "completed")
    validate_version_transition(version.lifecycle_status, "DRAFT")

    if page_count is not None:
        version.page_count = page_count
    if extracted_artifact_id is not None:
        version.extracted_artifact_id = extracted_artifact_id
    version.lifecycle_status = "DRAFT"

    job.status = "completed"
    job.completed_at = datetime.now(UTC)
    await session.flush()


async def fail_ingestion_job(
    session: AsyncSession,
    *,
    job: IngestionJob,
    version: DocumentVersion | None,
    error_code: str,
    error_message: str,
) -> None:
    """Record failure on both IngestionJob and associated DocumentVersion."""
    validate_job_transition(job.status, "failed")
    truncated = error_message[:1000]
    job.status = "failed"
    job.error_code = error_code[:64]
    job.error_message = truncated
    job.completed_at = datetime.now(UTC)

    if version is not None and version.lifecycle_status != "FAILED":
        validate_version_transition(version.lifecycle_status, "FAILED")
        version.lifecycle_status = "FAILED"
        version.error_message = truncated
    await session.flush()
