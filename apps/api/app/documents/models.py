"""Document, collection, version, and artifact SQLAlchemy models."""

from __future__ import annotations

import uuid

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, TenantMixin, TimestampMixin, UUIDv7PrimaryKeyMixin


class Collection(Base, UUIDv7PrimaryKeyMixin, TenantMixin, TimestampMixin):
    """Hierarchical workspace collection with composite tenant FKs (ADR-002)."""

    __tablename__ = "collections"
    __table_args__ = (
        UniqueConstraint("organization_id", "workspace_id", "id", name="uq_col_org_ws_id"),
        UniqueConstraint(
            "workspace_id",
            "parent_id",
            "name",
            name="uq_collection_scope_name",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "visibility IN ('workspace', 'restricted')",
            name="ck_collection_visibility",
        ),
        ForeignKeyConstraint(
            ["organization_id", "workspace_id"],
            ["workspaces.organization_id", "workspaces.id"],
            name="fk_collection_workspace",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "workspace_id", "parent_id"],
            ["collections.organization_id", "collections.workspace_id", "collections.id"],
            name="fk_collection_parent",
        ),
        Index("idx_collections_org_ws", "organization_id", "workspace_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    visibility: Mapped[str] = mapped_column(String(32), nullable=False, default="workspace")
