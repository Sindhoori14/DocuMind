"""Document listing, version queries, collection linkage, and manifest_epoch service."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.outbox import enqueue_outbox_event
from app.audit.service import record_audit_event
from app.core.exceptions import DocuMindError
from app.core.storage import ObjectStorageClient
from app.documents.lifecycle import validate_version_transition
from app.documents.models import Collection, Document, DocumentCollection, DocumentVersion
from app.documents.schemas import PublishVersionResponse
from app.ingestion.models import IngestionJob
from app.workspaces.models import Workspace


async def bump_workspace_manifest_epoch(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
) -> int:
    """Synchronously increment workspaces.manifest_epoch inside the active transaction."""
    await session.execute(
        update(Workspace)
        .where(Workspace.id == workspace_id, Workspace.organization_id == organization_id)
        .values(manifest_epoch=Workspace.manifest_epoch + 1)
    )
    epoch = (
        await session.execute(
            select(Workspace.manifest_epoch).where(
                Workspace.id == workspace_id,
                Workspace.organization_id == organization_id,
            )
        )
    ).scalar_one()
    return int(epoch)


async def get_document_in_org(
    session: AsyncSession,
    *,
    organization_id: UUID,
    document_id: UUID,
    include_deleted: bool = False,
) -> Document:
    stmt = select(Document).where(
        Document.id == document_id,
        Document.organization_id == organization_id,
    )
    if not include_deleted:
        stmt = stmt.where(Document.is_deleted.is_(False))
    doc = (await session.execute(stmt)).scalar_one_or_none()
    if doc is None:
        raise DocuMindError(
            status_code=404,
            code="DOCUMENT_NOT_FOUND",
            message="Document not found.",
        )
    return doc


async def list_workspace_documents(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    collection_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Document], int]:
    base = select(Document).where(
        Document.organization_id == organization_id,
        Document.workspace_id == workspace_id,
        Document.is_deleted.is_(False),
    )
    if collection_id is not None:
        base = base.join(
            DocumentCollection,
            (DocumentCollection.document_id == Document.id)
            & (DocumentCollection.organization_id == Document.organization_id)
            & (DocumentCollection.workspace_id == Document.workspace_id),
        ).where(DocumentCollection.collection_id == collection_id)

    count_stmt = select(func.count()).select_from(base.subquery())
    total = int((await session.execute(count_stmt)).scalar_one())
    rows = (
        await session.execute(
            base.order_by(Document.created_at.desc()).limit(limit).offset(offset)
        )
    ).scalars().all()
    return list(rows), total


async def list_document_versions(
    session: AsyncSession,
    *,
    organization_id: UUID,
    document_id: UUID,
) -> list[DocumentVersion]:
    rows = (
        await session.execute(
            select(DocumentVersion)
            .where(
                DocumentVersion.organization_id == organization_id,
                DocumentVersion.document_id == document_id,
            )
            .order_by(DocumentVersion.version_number.desc())
        )
    ).scalars().all()
    return list(rows)


async def list_document_ingestion_jobs(
    session: AsyncSession,
    *,
    organization_id: UUID,
    document_id: UUID,
) -> list[IngestionJob]:
    rows = (
        await session.execute(
            select(IngestionJob)
            .where(
                IngestionJob.organization_id == organization_id,
                IngestionJob.document_id == document_id,
            )
            .order_by(IngestionJob.created_at.desc())
        )
    ).scalars().all()
    return list(rows)


async def set_document_collections(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    document_id: UUID,
    collection_ids: list[UUID],
    actor_id: UUID,
) -> int:
    """Replace collection links for a document and bump manifest_epoch if visibility changes."""
    unique_ids = list(dict.fromkeys(collection_ids))
    if unique_ids:
        valid_cols = (
            await session.execute(
                select(Collection.id).where(
                    Collection.organization_id == organization_id,
                    Collection.workspace_id == workspace_id,
                    Collection.id.in_(unique_ids),
                )
            )
        ).scalars().all()
        if len(valid_cols) != len(unique_ids):
            raise DocuMindError(
                status_code=400,
                code="INVALID_COLLECTION_IDS",
                message="One or more collection IDs do not belong to this workspace.",
            )

    await session.execute(
        delete(DocumentCollection).where(
            DocumentCollection.organization_id == organization_id,
            DocumentCollection.workspace_id == workspace_id,
            DocumentCollection.document_id == document_id,
        )
    )
    for col_id in unique_ids:
        session.add(
            DocumentCollection(
                organization_id=organization_id,
                workspace_id=workspace_id,
                document_id=document_id,
                collection_id=col_id,
            )
        )
    epoch = await bump_workspace_manifest_epoch(
        session, organization_id=organization_id, workspace_id=workspace_id
    )
    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        action="document.collections_updated",
        resource_type="document",
        resource_id=document_id,
        details={"collection_count": len(unique_ids), "manifest_epoch": epoch},
    )
    await session.flush()
    return epoch


async def publish_document_version_mvp(
    session: AsyncSession,
    *,
    organization_id: UUID,
    document_id: UUID,
    version_id: UUID,
    actor_id: UUID,
) -> PublishVersionResponse:
    """Atomically archive prior published version and publish the target version (ADR-003)."""
    doc = await get_document_in_org(
        session,
        organization_id=organization_id,
        document_id=document_id,
        include_deleted=False,
    )
    ver = (
        await session.execute(
            select(DocumentVersion).where(
                DocumentVersion.id == version_id,
                DocumentVersion.organization_id == organization_id,
                DocumentVersion.document_id == document_id,
            )
        )
    ).scalar_one_or_none()
    if ver is None:
        raise DocuMindError(
            status_code=404,
            code="DOCUMENT_VERSION_NOT_FOUND",
            message="Document version not found.",
        )

    validate_version_transition(ver.lifecycle_status, "PUBLISHED")
    if not ver.storage_key.startswith("vault/"):
        raise DocuMindError(
            status_code=409,
            code="DOCUMENT_NOT_IN_VAULT",
            message="Only vault-promoted versions may be published.",
        )

    prior_published = (
        await session.execute(
            select(DocumentVersion).where(
                DocumentVersion.organization_id == organization_id,
                DocumentVersion.document_id == document_id,
                DocumentVersion.lifecycle_status == "PUBLISHED",
                DocumentVersion.id != ver.id,
            )
        )
    ).scalars().all()
    for old_ver in prior_published:
        validate_version_transition(old_ver.lifecycle_status, "ARCHIVED")
        old_ver.lifecycle_status = "ARCHIVED"

    now = datetime.now(UTC)
    ver.lifecycle_status = "PUBLISHED"
    ver.published_by = actor_id
    ver.published_at = now
    doc.published_version_id = ver.id

    epoch = await bump_workspace_manifest_epoch(
        session,
        organization_id=organization_id,
        workspace_id=doc.workspace_id,
    )
    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        action="document.published",
        resource_type="document_version",
        resource_id=ver.id,
        details={
            "document_id": str(doc.id),
            "workspace_id": str(doc.workspace_id),
            "version_number": ver.version_number,
            "manifest_epoch": epoch,
        },
    )
    await enqueue_outbox_event(
        session,
        organization_id=organization_id,
        aggregate_type="document_version",
        aggregate_id=ver.id,
        event_type="document.published",
        payload={
            "document_id": str(doc.id),
            "workspace_id": str(doc.workspace_id),
            "version_id": str(ver.id),
            "version_number": ver.version_number,
            "manifest_epoch": epoch,
        },
        idempotency_key=f"document.published:{ver.id}",
    )
    await session.flush()
    return PublishVersionResponse(
        document_id=doc.id,
        version_id=ver.id,
        lifecycle_status=ver.lifecycle_status,
        published_version_id=ver.id,
        manifest_epoch=epoch,
    )


async def soft_delete_document(
    session: AsyncSession,
    *,
    organization_id: UUID,
    document_id: UUID,
    actor_id: UUID,
) -> dict[str, Any]:
    """Soft-delete a document unless under legal hold, bumping manifest_epoch (ADR-013)."""
    doc = await get_document_in_org(
        session,
        organization_id=organization_id,
        document_id=document_id,
        include_deleted=False,
    )
    if doc.legal_hold:
        raise DocuMindError(
            status_code=409,
            code="DOCUMENT_UNDER_LEGAL_HOLD",
            message="Document cannot be deleted while under legal hold.",
        )

    doc.is_deleted = True
    doc.deleted_at = datetime.now(UTC)

    epoch = await bump_workspace_manifest_epoch(
        session,
        organization_id=organization_id,
        workspace_id=doc.workspace_id,
    )
    await record_audit_event(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        action="document.soft_deleted",
        resource_type="document",
        resource_id=doc.id,
        details={"workspace_id": str(doc.workspace_id), "manifest_epoch": epoch},
    )
    await enqueue_outbox_event(
        session,
        organization_id=organization_id,
        aggregate_type="document",
        aggregate_id=doc.id,
        event_type="document.soft_deleted",
        payload={
            "document_id": str(doc.id),
            "workspace_id": str(doc.workspace_id),
            "manifest_epoch": epoch,
        },
        idempotency_key=f"document.soft_deleted:{doc.id}",
    )
    await session.flush()
    return {
        "document_id": str(doc.id),
        "is_deleted": True,
        "manifest_epoch": epoch,
    }


async def purge_deleted_documents_and_gc(
    session: AsyncSession,
    *,
    storage: ObjectStorageClient,
    organization_id: UUID,
    retention_cutoff: datetime | None = None,
    limit: int = 100,
) -> int:
    """Hard-delete expired non-held documents and purge their object-storage keys (ADR-013)."""
    stmt = (
        select(Document)
        .where(
            Document.organization_id == organization_id,
            Document.is_deleted.is_(True),
            Document.legal_hold.is_(False),
            Document.deleted_at.is_not(None),
        )
        .order_by(Document.deleted_at.asc())
        .limit(limit)
    )
    if retention_cutoff is not None:
        stmt = stmt.where(Document.deleted_at <= retention_cutoff)

    docs = (await session.execute(stmt)).scalars().all()
    if not docs:
        return 0

    keys_to_delete: list[str] = []
    for doc in docs:
        ver_keys = (
            await session.execute(
                select(DocumentVersion.storage_key).where(
                    DocumentVersion.organization_id == organization_id,
                    DocumentVersion.document_id == doc.id,
                )
            )
        ).scalars().all()
        keys_to_delete.extend(k for k in ver_keys if k)

        await record_audit_event(
            session,
            organization_id=organization_id,
            actor_id=None,
            action="document.purged",
            resource_type="document",
            resource_id=doc.id,
            details={"workspace_id": str(doc.workspace_id), "object_count": len(ver_keys)},
        )
        await session.delete(doc)

    await session.flush()
    for key in dict.fromkeys(keys_to_delete):
        storage.delete_object(key)
    return len(docs)
