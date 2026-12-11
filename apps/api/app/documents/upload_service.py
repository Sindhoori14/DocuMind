"""Two-stage quarantine-to-vault document upload orchestration (ADR-004)."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.outbox import enqueue_outbox_event
from app.audit.service import record_audit_event
from app.core.exceptions import DocuMindError
from app.core.models import uuid7
from app.core.storage import (
    ObjectStorageClient,
    build_quarantine_key,
    build_vault_key,
)
from app.documents.lifecycle import validate_version_transition
from app.documents.models import Document, DocumentVersion
from app.documents.schemas import (
    UploadCompleteResponse,
    UploadInitRequest,
    UploadInitResponse,
)
from app.documents.service import set_document_collections
from app.documents.validation import validate_uploaded_bytes
from app.ingestion.models import IngestionJob

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
_EXTENSION_TO_DOC_TYPE: dict[str, str] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".csv": "csv",
    ".txt": "txt",
    ".md": "md",
}
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _detect_doc_type_from_filename(filename: str) -> str:
    _, ext = os.path.splitext(filename.strip().lower())
    doc_type = _EXTENSION_TO_DOC_TYPE.get(ext)
    if doc_type is None:
        raise DocuMindError(
            status_code=415,
            code="UNSUPPORTED_FILE_EXTENSION",
            message=f"Unsupported file extension: {ext or 'none'}",
        )
    return doc_type


def _slugify_title(title: str) -> str:
    base = _SLUG_RE.sub("-", title.strip().lower()).strip("-") or "document"
    return f"{base[:120]}-{uuid7().hex[:6]}"


async def init_document_upload(
    session: AsyncSession,
    *,
    storage: ObjectStorageClient,
    organization_id: UUID,
    workspace_id: UUID,
    user_id: UUID,
    payload: UploadInitRequest,
) -> UploadInitResponse:
    """Create document/version in UPLOADING state and return quarantine presigned PUT URL."""
    if payload.file_size_bytes > MAX_UPLOAD_BYTES:
        raise DocuMindError(
            status_code=413,
            code="FILE_TOO_LARGE",
            message=f"File exceeds maximum allowed size of {MAX_UPLOAD_BYTES} bytes.",
        )

    doc_type = _detect_doc_type_from_filename(payload.filename)
    clean_filename = os.path.basename(payload.filename.strip())

    if payload.document_id is not None:
        doc = (
            await session.execute(
                select(Document).where(
                    Document.id == payload.document_id,
                    Document.organization_id == organization_id,
                    Document.workspace_id == workspace_id,
                    Document.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if doc is None:
            raise DocuMindError(
                status_code=404,
                code="DOCUMENT_NOT_FOUND",
                message="Target document not found in workspace.",
            )
        max_ver = (
            await session.execute(
                select(func.coalesce(func.max(DocumentVersion.version_number), 0)).where(
                    DocumentVersion.document_id == doc.id
                )
            )
        ).scalar_one()
        next_ver_num = int(max_ver) + 1
    else:
        doc_title = (payload.title or clean_filename).strip()[:255]
        doc = Document(
            organization_id=organization_id,
            workspace_id=workspace_id,
            title=doc_title,
            slug=_slugify_title(doc_title),
            doc_type=doc_type,
            visibility=payload.visibility,
            created_by=user_id,
        )
        session.add(doc)
        await session.flush()
        next_ver_num = 1

    upload_id = uuid7()
    obj_uuid = uuid7()
    quarantine_key = build_quarantine_key(
        organization_id=organization_id,
        upload_id=upload_id,
        object_uuid=obj_uuid,
    )
    ver = DocumentVersion(
        organization_id=organization_id,
        workspace_id=workspace_id,
        document_id=doc.id,
        version_number=next_ver_num,
        storage_key=quarantine_key,
        filename=clean_filename,
        mime_type=payload.mime_type.split(";")[0].strip().lower(),
        file_size_bytes=payload.file_size_bytes,
        sha256_hash="0" * 64,
        lifecycle_status="UPLOADING",
        uploaded_by=user_id,
    )
    session.add(ver)
    await session.flush()
    doc.current_version_id = ver.id

    if payload.collection_ids:
        await set_document_collections(
            session,
            organization_id=organization_id,
            workspace_id=workspace_id,
            document_id=doc.id,
            collection_ids=payload.collection_ids,
            actor_id=user_id,
        )

    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=user_id,
        action="document_version.upload_initialized",
        resource_type="document_version",
        resource_id=ver.id,
        details={"document_id": str(doc.id), "version_number": next_ver_num},
    )
    expires_in = 900
    put_url = storage.generate_presigned_put_url(
        quarantine_key,
        content_type=ver.mime_type,
        expires_in_seconds=expires_in,
    )
    await session.flush()
    return UploadInitResponse(
        document_id=doc.id,
        version_id=ver.id,
        version_number=next_ver_num,
        quarantine_key=quarantine_key,
        presigned_put_url=put_url,
        expires_in_seconds=expires_in,
    )


async def complete_document_upload(
    session: AsyncSession,
    *,
    storage: ObjectStorageClient,
    organization_id: UUID,
    document_id: UUID,
    version_id: UUID,
    user_id: UUID,
) -> UploadCompleteResponse:
    """Inspect quarantined object bytes, promote to private vault, and enqueue ingestion."""
    ver = (
        await session.execute(
            select(DocumentVersion).where(
                DocumentVersion.id == version_id,
                DocumentVersion.document_id == document_id,
                DocumentVersion.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    if ver is None:
        raise DocuMindError(
            status_code=404,
            code="DOCUMENT_VERSION_NOT_FOUND",
            message="Document version not found.",
        )

    validate_version_transition(ver.lifecycle_status, "QUARANTINED")
    ver.lifecycle_status = "QUARANTINED"
    await session.flush()

    quarantine_key = ver.storage_key
    try:
        raw_bytes = storage.read_object_bytes(quarantine_key, max_bytes=MAX_UPLOAD_BYTES)
    except Exception as exc:
        ver.lifecycle_status = "FAILED"
        ver.error_message = f"Failed reading quarantined object: {exc}"
        with contextlib.suppress(Exception):
            storage.delete_object(quarantine_key)
        await session.commit()
        raise DocuMindError(
            status_code=400,
            code="QUARANTINE_READ_FAILED",
            message="Uploaded object missing or exceeds maximum size.",
        ) from exc

    if len(raw_bytes) == 0:
        ver.lifecycle_status = "FAILED"
        ver.error_message = "Uploaded object is empty."
        storage.delete_object(quarantine_key)
        await session.commit()
        raise DocuMindError(
            status_code=400,
            code="EMPTY_FILE_NOT_ALLOWED",
            message="Uploaded file must not be empty.",
        )

    actual_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    actual_size = len(raw_bytes)

    doc = (
        await session.execute(
            select(Document).where(
                Document.id == document_id,
                Document.organization_id == organization_id,
            )
        )
    ).scalar_one()

    try:
        validated_pages = validate_uploaded_bytes(doc_type=doc.doc_type, raw_bytes=raw_bytes)
    except DocuMindError as exc:
        ver.lifecycle_status = "FAILED"
        ver.error_message = exc.message
        with contextlib.suppress(Exception):
            storage.delete_object(quarantine_key)
        await session.commit()
        raise

    vault_key = build_vault_key(
        organization_id=organization_id,
        workspace_id=ver.workspace_id,
        document_id=document_id,
        version_number=ver.version_number,
        object_uuid=uuid7(),
    )
    storage.promote_to_vault(quarantine_key, vault_key)

    validate_version_transition(ver.lifecycle_status, "PROCESSING")
    ver.storage_key = vault_key
    ver.sha256_hash = actual_sha256
    ver.file_size_bytes = actual_size
    ver.page_count = validated_pages
    ver.lifecycle_status = "PROCESSING"

    job = IngestionJob(
        organization_id=organization_id,
        workspace_id=ver.workspace_id,
        document_id=document_id,
        document_version_id=ver.id,
        idempotency_key=f"ingest:{ver.id}:{actual_sha256[:16]}",
        queue_name="ingestion_fast",
        status="queued",
    )
    session.add(job)
    await session.flush()

    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=user_id,
        action="document_version.promoted_to_vault",
        resource_type="document_version",
        resource_id=ver.id,
        details={"doc_type": doc.doc_type, "file_size_bytes": actual_size},
    )
    await enqueue_outbox_event(
        session,
        organization_id=organization_id,
        aggregate_type="document_version",
        aggregate_id=ver.id,
        event_type="document.uploaded",
        payload={
            "document_id": str(document_id),
            "version_id": str(ver.id),
            "workspace_id": str(ver.workspace_id),
            "ingestion_job_id": str(job.id),
        },
        idempotency_key=f"outbox:doc_uploaded:{ver.id}",
    )
    await session.flush()

    return UploadCompleteResponse(
        document_id=document_id,
        version_id=ver.id,
        lifecycle_status=ver.lifecycle_status,
        sha256_hash=actual_sha256,
        file_size_bytes=actual_size,
        ingestion_job_id=job.id,
    )
