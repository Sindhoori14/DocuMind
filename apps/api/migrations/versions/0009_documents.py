"""Documents and document_collections tables with composite FKs and RLS.

Revision ID: 0009_documents
Revises: 0008_collections
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.core.rls import tenant_rls_statements

revision = "0009_documents"
down_revision = "0008_collections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("slug", sa.String(length=160), nullable=False),
        sa.Column("doc_type", sa.String(length=32), nullable=False),
        sa.Column("visibility", sa.String(length=32), nullable=False, server_default="workspace"),
        sa.Column("current_version_id", sa.Uuid(), nullable=True),
        sa.Column("published_version_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_by",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("legal_hold", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("organization_id", "workspace_id", "id", name="uq_doc_org_ws_id"),
        sa.UniqueConstraint("workspace_id", "slug", name="uq_doc_ws_slug"),
        sa.CheckConstraint("visibility IN ('workspace', 'restricted')", name="ck_doc_visibility"),
        sa.CheckConstraint(
            "doc_type IN ('pdf', 'docx', 'xlsx', 'csv', 'txt', 'md')",
            name="ck_doc_type",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workspace_id"],
            ["workspaces.organization_id", "workspaces.id"],
            name="fk_doc_workspace",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "idx_doc_org_ws_deleted",
        "documents",
        ["organization_id", "workspace_id", "is_deleted"],
    )

    op.create_table(
        "document_collections",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), primary_key=True),
        sa.Column("collection_id", sa.Uuid(), primary_key=True),
        sa.ForeignKeyConstraint(
            ["organization_id", "workspace_id", "document_id"],
            ["documents.organization_id", "documents.workspace_id", "documents.id"],
            name="fk_doccol_doc",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workspace_id", "collection_id"],
            ["collections.organization_id", "collections.workspace_id", "collections.id"],
            name="fk_doccol_col",
            ondelete="CASCADE",
        ),
    )

    for tbl in ("documents", "document_collections"):
        for stmt in tenant_rls_statements(tbl):
            op.execute(stmt)


def downgrade() -> None:
    op.drop_table("document_collections")
    op.drop_index("idx_doc_org_ws_deleted", table_name="documents")
    op.drop_table("documents")
