"""Document and collection REST API endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import AuthPrincipal, get_tenant_principal
from app.core.database import get_db_session
from app.core.exceptions import DocuMindError
from app.core.storage import ObjectStorageClient, get_storage_client
from app.documents.collections_service import (
    CollectionCreate,
    CollectionOut,
    CollectionUpdate,
    create_collection,
    delete_collection,
    list_collections,
    update_collection,
)
from app.documents.models import Collection, Document, DocumentVersion
from app.documents.schemas import (
    DocumentCollectionsUpdate,
    DocumentListOut,
    DocumentOut,
    DocumentVersionOut,
    IngestionJobOut,
    PublishVersionResponse,
    UploadCompleteResponse,
    UploadInitRequest,
    UploadInitResponse,
)
from app.documents.service import (
    get_document_in_org,
    list_document_ingestion_jobs,
    list_document_versions,
    list_workspace_documents,
    publish_document_version_mvp,
    set_document_collections,
    soft_delete_document,
)
from app.documents.upload_service import complete_document_upload, init_document_upload
from app.rbac.dependencies import require_workspace_permission, verify_workspace_permission

router = APIRouter(tags=["documents", "collections"])


def _col_out(c: Collection) -> CollectionOut:
    return CollectionOut(
        id=c.id,
        organization_id=c.organization_id,
        workspace_id=c.workspace_id,
        parent_id=c.parent_id,
        name=c.name,
        description=c.description,
        visibility=c.visibility,
    )


def _doc_out(d: Document) -> DocumentOut:
    return DocumentOut(
        id=d.id,
        organization_id=d.organization_id,
        workspace_id=d.workspace_id,
        title=d.title,
        slug=d.slug,
        doc_type=d.doc_type,
        visibility=d.visibility,
        current_version_id=d.current_version_id,
        published_version_id=d.published_version_id,
        is_deleted=d.is_deleted,
        legal_hold=d.legal_hold,
        created_by=d.created_by,
        created_at=d.created_at,
        updated_at=d.updated_at,
    )


def _ver_out(v: DocumentVersion) -> DocumentVersionOut:
    return DocumentVersionOut(
        id=v.id,
        document_id=v.document_id,
        version_number=v.version_number,
        filename=v.filename,
        mime_type=v.mime_type,
        file_size_bytes=v.file_size_bytes,
        sha256_hash=v.sha256_hash,
        page_count=v.page_count,
        lifecycle_status=v.lifecycle_status,
        error_message=v.error_message,
        uploaded_by=v.uploaded_by,
        published_by=v.published_by,
        published_at=v.published_at,
        created_at=v.created_at,
    )


@router.get("/workspaces/{workspace_id}/collections", response_model=list[CollectionOut])
async def list_collections_endpoint(
    workspace_id: UUID,
    principal: AuthPrincipal = Depends(require_workspace_permission("document:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[CollectionOut]:
    assert principal.organization_id is not None
    rows = await list_collections(
        session, organization_id=principal.organization_id, workspace_id=workspace_id
    )
    return [_col_out(c) for c in rows]


@router.post(
    "/workspaces/{workspace_id}/collections",
    response_model=CollectionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_collection_endpoint(
    workspace_id: UUID,
    payload: CollectionCreate,
    principal: AuthPrincipal = Depends(require_workspace_permission("document:create")),
    session: AsyncSession = Depends(get_db_session),
) -> CollectionOut:
    assert principal.organization_id is not None
    col = await create_collection(
        session,
        organization_id=principal.organization_id,
        workspace_id=workspace_id,
        payload=payload,
    )
    return _col_out(col)


@router.patch(
    "/workspaces/{workspace_id}/collections/{collection_id}",
    response_model=CollectionOut,
)
async def update_collection_endpoint(
    workspace_id: UUID,
    collection_id: UUID,
    payload: CollectionUpdate,
    principal: AuthPrincipal = Depends(require_workspace_permission("document:create")),
    session: AsyncSession = Depends(get_db_session),
) -> CollectionOut:
    assert principal.organization_id is not None
    col = await update_collection(
        session,
        organization_id=principal.organization_id,
        workspace_id=workspace_id,
        collection_id=collection_id,
        payload=payload,
    )
    return _col_out(col)


@router.delete(
    "/workspaces/{workspace_id}/collections/{collection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_collection_endpoint(
    workspace_id: UUID,
    collection_id: UUID,
    principal: AuthPrincipal = Depends(require_workspace_permission("document:delete")),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    assert principal.organization_id is not None
    await delete_collection(
        session,
        organization_id=principal.organization_id,
        workspace_id=workspace_id,
        collection_id=collection_id,
    )


@router.get("/workspaces/{workspace_id}/documents", response_model=DocumentListOut)
async def list_documents_endpoint(
    workspace_id: UUID,
    collection_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: AuthPrincipal = Depends(require_workspace_permission("document:read")),
    session: AsyncSession = Depends(get_db_session),
) -> DocumentListOut:
    assert principal.organization_id is not None
    docs, total = await list_workspace_documents(
        session,
        organization_id=principal.organization_id,
        workspace_id=workspace_id,
        collection_id=collection_id,
        limit=limit,
        offset=offset,
    )
    return DocumentListOut(
        items=[_doc_out(d) for d in docs],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/documents/{document_id}", response_model=DocumentOut)
async def get_document_endpoint(
    document_id: UUID,
    principal: AuthPrincipal = Depends(get_tenant_principal),
    session: AsyncSession = Depends(get_db_session),
) -> DocumentOut:
    assert principal.organization_id is not None
    doc = await get_document_in_org(
        session, organization_id=principal.organization_id, document_id=document_id
    )
    await verify_workspace_permission(
        session,
        principal=principal,
        workspace_id=doc.workspace_id,
        permission_code="document:read",
    )
    return _doc_out(doc)


@router.get("/documents/{document_id}/versions", response_model=list[DocumentVersionOut])
async def list_document_versions_endpoint(
    document_id: UUID,
    principal: AuthPrincipal = Depends(get_tenant_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[DocumentVersionOut]:
    assert principal.organization_id is not None
    doc = await get_document_in_org(
        session, organization_id=principal.organization_id, document_id=document_id
    )
    await verify_workspace_permission(
        session,
        principal=principal,
        workspace_id=doc.workspace_id,
        permission_code="document:read",
    )
    rows = await list_document_versions(
        session, organization_id=principal.organization_id, document_id=document_id
    )
    return [_ver_out(v) for v in rows]


@router.get("/documents/{document_id}/ingestion-status", response_model=list[IngestionJobOut])
async def get_ingestion_status_endpoint(
    document_id: UUID,
    principal: AuthPrincipal = Depends(get_tenant_principal),
    session: AsyncSession = Depends(get_db_session),
) -> list[IngestionJobOut]:
    assert principal.organization_id is not None
    doc = await get_document_in_org(
        session, organization_id=principal.organization_id, document_id=document_id
    )
    await verify_workspace_permission(
        session,
        principal=principal,
        workspace_id=doc.workspace_id,
        permission_code="document:read",
    )
    jobs = await list_document_ingestion_jobs(
        session, organization_id=principal.organization_id, document_id=document_id
    )
    return [
        IngestionJobOut(
            id=j.id,
            document_id=j.document_id,
            document_version_id=j.document_version_id,
            queue_name=j.queue_name,
            status=j.status,
            attempts=j.attempts,
            error_code=j.error_code,
            error_message=j.error_message,
            started_at=j.started_at,
            completed_at=j.completed_at,
            created_at=j.created_at,
        )
        for j in jobs
    ]


@router.put("/documents/{document_id}/collections")
async def update_document_collections_endpoint(
    document_id: UUID,
    payload: DocumentCollectionsUpdate,
    principal: AuthPrincipal = Depends(get_tenant_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, int]:
    assert principal.organization_id is not None
    doc = await get_document_in_org(
        session, organization_id=principal.organization_id, document_id=document_id
    )
    await verify_workspace_permission(
        session,
        principal=principal,
        workspace_id=doc.workspace_id,
        permission_code="document:create",
    )
    epoch = await set_document_collections(
        session,
        organization_id=principal.organization_id,
        workspace_id=doc.workspace_id,
        document_id=doc.id,
        collection_ids=payload.collection_ids,
        actor_id=principal.user.id,
    )
    return {"manifest_epoch": epoch}


@router.post(
    "/workspaces/{workspace_id}/documents/uploads/init",
    response_model=UploadInitResponse,
    status_code=status.HTTP_201_CREATED,
)
async def init_upload_endpoint(
    workspace_id: UUID,
    payload: UploadInitRequest,
    principal: AuthPrincipal = Depends(require_workspace_permission("document:create")),
    session: AsyncSession = Depends(get_db_session),
    storage: ObjectStorageClient = Depends(get_storage_client),
) -> UploadInitResponse:
    assert principal.organization_id is not None
    return await init_document_upload(
        session,
        storage=storage,
        organization_id=principal.organization_id,
        workspace_id=workspace_id,
        user_id=principal.user.id,
        payload=payload,
    )


@router.post(
    "/documents/{document_id}/versions/{version_id}/complete",
    response_model=UploadCompleteResponse,
)
async def complete_upload_endpoint(
    document_id: UUID,
    version_id: UUID,
    principal: AuthPrincipal = Depends(get_tenant_principal),
    session: AsyncSession = Depends(get_db_session),
    storage: ObjectStorageClient = Depends(get_storage_client),
) -> UploadCompleteResponse:
    assert principal.organization_id is not None
    doc = await get_document_in_org(
        session, organization_id=principal.organization_id, document_id=document_id
    )
    await verify_workspace_permission(
        session,
        principal=principal,
        workspace_id=doc.workspace_id,
        permission_code="document:create",
    )
    return await complete_document_upload(
        session,
        storage=storage,
        organization_id=principal.organization_id,
        document_id=document_id,
        version_id=version_id,
        user_id=principal.user.id,
    )


@router.get("/documents/{document_id}/download-url")
async def get_download_url_endpoint(
    document_id: UUID,
    principal: AuthPrincipal = Depends(get_tenant_principal),
    session: AsyncSession = Depends(get_db_session),
    storage: ObjectStorageClient = Depends(get_storage_client),
) -> dict[str, str]:
    assert principal.organization_id is not None
    doc = await get_document_in_org(
        session, organization_id=principal.organization_id, document_id=document_id
    )
    await verify_workspace_permission(
        session,
        principal=principal,
        workspace_id=doc.workspace_id,
        permission_code="document:read",
    )
    target_version_id = doc.published_version_id or doc.current_version_id
    if target_version_id is None:
        raise DocuMindError(
            status_code=404,
            code="DOCUMENT_VERSION_NOT_FOUND",
            message="No downloadable version exists for this document.",
        )
    versions = await list_document_versions(
        session, organization_id=principal.organization_id, document_id=doc.id
    )
    ver = next((v for v in versions if v.id == target_version_id), None)
    if ver is None or not ver.storage_key.startswith("vault/"):
        raise DocuMindError(
            status_code=409,
            code="DOCUMENT_NOT_IN_VAULT",
            message="Document version is not yet promoted to private vault.",
        )
    return {"download_url": storage.generate_presigned_get_url(ver.storage_key)}


@router.post(
    "/documents/{document_id}/versions/{version_id}/publish",
    response_model=PublishVersionResponse,
)
async def publish_document_version_endpoint(
    document_id: UUID,
    version_id: UUID,
    principal: AuthPrincipal = Depends(get_tenant_principal),
    session: AsyncSession = Depends(get_db_session),
) -> PublishVersionResponse:
    assert principal.organization_id is not None
    doc = await get_document_in_org(
        session, organization_id=principal.organization_id, document_id=document_id
    )
    await verify_workspace_permission(
        session,
        principal=principal,
        workspace_id=doc.workspace_id,
        permission_code="document:publish_mvp",
    )
    return await publish_document_version_mvp(
        session,
        organization_id=principal.organization_id,
        document_id=document_id,
        version_id=version_id,
        actor_id=principal.user.id,
    )


@router.delete("/documents/{document_id}")
async def soft_delete_document_endpoint(
    document_id: UUID,
    principal: AuthPrincipal = Depends(get_tenant_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, object]:
    assert principal.organization_id is not None
    doc = await get_document_in_org(
        session, organization_id=principal.organization_id, document_id=document_id
    )
    await verify_workspace_permission(
        session,
        principal=principal,
        workspace_id=doc.workspace_id,
        permission_code="document:delete",
    )
    return await soft_delete_document(
        session,
        organization_id=principal.organization_id,
        document_id=document_id,
        actor_id=principal.user.id,
    )
