"""Collection CRUD service with parent-cycle prevention and uniqueness checks."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DocuMindError
from app.documents.models import Collection


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=1000)
    parent_id: UUID | None = None
    visibility: str = Field(default="workspace", pattern="^(workspace|restricted)$")


class CollectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=1000)
    parent_id: UUID | None = None
    visibility: str | None = Field(default=None, pattern="^(workspace|restricted)$")


class CollectionOut(BaseModel):
    id: UUID
    organization_id: UUID
    workspace_id: UUID
    parent_id: UUID | None
    name: str
    description: str | None
    visibility: str


async def _ensure_no_cycle(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    collection_id: UUID | None,
    candidate_parent_id: UUID | None,
) -> None:
    if candidate_parent_id is None:
        return
    if collection_id is not None and candidate_parent_id == collection_id:
        raise DocuMindError(
            status_code=400,
            code="COLLECTION_CYCLE_DETECTED",
            message="A collection cannot be its own parent.",
        )

    cursor: UUID | None = candidate_parent_id
    visited: set[UUID] = set()
    while cursor is not None:
        if cursor in visited or (collection_id is not None and cursor == collection_id):
            raise DocuMindError(
                status_code=400,
                code="COLLECTION_CYCLE_DETECTED",
                message="Parent assignment would create a collection hierarchy cycle.",
            )
        visited.add(cursor)
        parent_row = (
            await session.execute(
                select(Collection).where(
                    Collection.id == cursor,
                    Collection.organization_id == organization_id,
                    Collection.workspace_id == workspace_id,
                )
            )
        ).scalar_one_or_none()
        if parent_row is None:
            raise DocuMindError(
                status_code=404,
                code="PARENT_COLLECTION_NOT_FOUND",
                message="Parent collection not found in this workspace.",
            )
        cursor = parent_row.parent_id


async def _ensure_unique_name_in_scope(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    parent_id: UUID | None,
    name: str,
    exclude_id: UUID | None = None,
) -> None:
    stmt = select(Collection).where(
        Collection.workspace_id == workspace_id,
        Collection.name == name,
    )
    if parent_id is None:
        stmt = stmt.where(Collection.parent_id.is_(None))
    else:
        stmt = stmt.where(Collection.parent_id == parent_id)
    if exclude_id is not None:
        stmt = stmt.where(Collection.id != exclude_id)

    if (await session.execute(stmt)).scalar_one_or_none() is not None:
        raise DocuMindError(
            status_code=409,
            code="COLLECTION_NAME_CONFLICT",
            message="A collection with this name already exists under the same parent.",
        )


async def list_collections(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
) -> list[Collection]:
    rows = (
        await session.execute(
            select(Collection)
            .where(
                Collection.organization_id == organization_id,
                Collection.workspace_id == workspace_id,
            )
            .order_by(Collection.name.asc())
        )
    ).scalars().all()
    return list(rows)


async def create_collection(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    payload: CollectionCreate,
) -> Collection:
    clean_name = payload.name.strip()
    await _ensure_no_cycle(
        session,
        organization_id=organization_id,
        workspace_id=workspace_id,
        collection_id=None,
        candidate_parent_id=payload.parent_id,
    )
    await _ensure_unique_name_in_scope(
        session,
        workspace_id=workspace_id,
        parent_id=payload.parent_id,
        name=clean_name,
    )
    col = Collection(
        organization_id=organization_id,
        workspace_id=workspace_id,
        parent_id=payload.parent_id,
        name=clean_name,
        description=payload.description,
        visibility=payload.visibility,
    )
    session.add(col)
    await session.flush()
    return col


async def update_collection(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    collection_id: UUID,
    payload: CollectionUpdate,
) -> Collection:
    col = (
        await session.execute(
            select(Collection).where(
                Collection.id == collection_id,
                Collection.organization_id == organization_id,
                Collection.workspace_id == workspace_id,
            )
        )
    ).scalar_one_or_none()
    if col is None:
        raise DocuMindError(
            status_code=404,
            code="COLLECTION_NOT_FOUND",
            message="Collection not found.",
        )

    next_parent = payload.parent_id if "parent_id" in payload.model_fields_set else col.parent_id
    next_name = payload.name.strip() if payload.name is not None else col.name

    await _ensure_no_cycle(
        session,
        organization_id=organization_id,
        workspace_id=workspace_id,
        collection_id=col.id,
        candidate_parent_id=next_parent,
    )
    await _ensure_unique_name_in_scope(
        session,
        workspace_id=workspace_id,
        parent_id=next_parent,
        name=next_name,
        exclude_id=col.id,
    )

    col.parent_id = next_parent
    col.name = next_name
    if payload.description is not None:
        col.description = payload.description
    if payload.visibility is not None:
        col.visibility = payload.visibility
    await session.flush()
    return col


async def delete_collection(
    session: AsyncSession,
    *,
    organization_id: UUID,
    workspace_id: UUID,
    collection_id: UUID,
) -> None:
    col = (
        await session.execute(
            select(Collection).where(
                Collection.id == collection_id,
                Collection.organization_id == organization_id,
                Collection.workspace_id == workspace_id,
            )
        )
    ).scalar_one_or_none()
    if col is None:
        raise DocuMindError(
            status_code=404,
            code="COLLECTION_NOT_FOUND",
            message="Collection not found.",
        )
    await session.delete(col)
    await session.flush()
