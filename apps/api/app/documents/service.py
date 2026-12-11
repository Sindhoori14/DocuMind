"""Document listing, version queries, collection linkage, and manifest_epoch service."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.core.exceptions import DocuMindError
from app.documents.models import Collection, Document, DocumentCollection, DocumentVersion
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
