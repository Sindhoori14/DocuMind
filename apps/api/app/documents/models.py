"""Document, collection, version, and artifact SQLAlchemy models."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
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


class Document(Base, UUIDv7PrimaryKeyMixin, TenantMixin, TimestampMixin):
    """Logical enterprise document anchored to workspace with legal_hold and soft-delete."""

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("organization_id", "workspace_id", "id", name="uq_doc_org_ws_id"),
        UniqueConstraint("workspace_id", "slug", name="uq_doc_ws_slug"),
        CheckConstraint("visibility IN ('workspace', 'restricted')", name="ck_doc_visibility"),
        CheckConstraint(
            "doc_type IN ('pdf', 'docx', 'xlsx', 'csv', 'txt', 'md')",
            name="ck_doc_type",
        ),
        ForeignKeyConstraint(
            ["organization_id", "workspace_id"],
            ["workspaces.organization_id", "workspaces.id"],
            name="fk_doc_workspace",
            ondelete="CASCADE",
        ),
        Index("idx_doc_org_ws_deleted", "organization_id", "workspace_id", "is_deleted"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    visibility: Mapped[str] = mapped_column(String(32), nullable=False, default="workspace")
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    published_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    legal_hold: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class DocumentCollection(Base, TenantMixin):
    """Many-to-many document categorization enforcing same-org/same-workspace composite FKs."""

    __tablename__ = "document_collections"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "workspace_id", "document_id"],
            ["documents.organization_id", "documents.workspace_id", "documents.id"],
            name="fk_doccol_doc",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "workspace_id", "collection_id"],
            ["collections.organization_id", "collections.workspace_id", "collections.id"],
            name="fk_doccol_col",
            ondelete="CASCADE",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    collection_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)


class DocumentVersion(Base, UUIDv7PrimaryKeyMixin, TenantMixin, TimestampMixin):
    """Immutable document file snapshot & controlled lifecycle state (ADR-003)."""

    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("organization_id", "workspace_id", "id", name="uq_ver_org_ws_id"),
        UniqueConstraint(
            "organization_id",
            "workspace_id",
            "document_id",
            "id",
            name="uq_ver_org_ws_doc_id",
        ),
        UniqueConstraint("document_id", "version_number", name="uq_ver_doc_num"),
        CheckConstraint("version_number >= 1", name="ck_ver_number_positive"),
        CheckConstraint("file_size_bytes >= 0", name="ck_ver_size_nonneg"),
        CheckConstraint(
            "lifecycle_status IN ("
            "'UPLOADING','QUARANTINED','PROCESSING','FAILED',"
            "'DRAFT','IN_REVIEW','REJECTED','APPROVED','PUBLISHED','ARCHIVED'"
            ")",
            name="ck_ver_lifecycle_status",
        ),
        ForeignKeyConstraint(
            ["organization_id", "workspace_id", "document_id"],
            ["documents.organization_id", "documents.workspace_id", "documents.id"],
            name="fk_ver_document",
            ondelete="CASCADE",
        ),
        Index("idx_doc_versions_doc_status", "document_id", "lifecycle_status"),
        Index("idx_doc_versions_org_sha256", "organization_id", "sha256_hash"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(150), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extracted_artifact_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    lifecycle_status: Mapped[str] = mapped_column(String(32), nullable=False, default="UPLOADING")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    published_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ContentArtifact(Base, UUIDv7PrimaryKeyMixin, TenantMixin):
    """Immutable extracted content snapshot linked to a document_version (ADR-005)."""

    __tablename__ = "content_artifacts"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "workspace_id",
            "document_version_id",
            "id",
            name="uq_artifact_org_ws_ver_id",
        ),
        ForeignKeyConstraint(
            ["organization_id", "workspace_id", "document_id", "document_version_id"],
            [
                "document_versions.organization_id",
                "document_versions.workspace_id",
                "document_versions.document_id",
                "document_versions.id",
            ],
            name="fk_artifact_version",
            ondelete="CASCADE",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    extractor_name: Mapped[str] = mapped_column(String(80), nullable=False)
    extractor_version: Mapped[str] = mapped_column(String(40), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    extracted_text: Mapped[str] = mapped_column(Text, nullable=False)
    blocks_json: Mapped[list[dict[str, object]]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
