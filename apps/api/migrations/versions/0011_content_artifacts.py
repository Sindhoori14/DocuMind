"""Content artifacts table for immutable extracted document snapshots.

Revision ID: 0011_content_artifacts
Revises: 0010_document_versions
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.rls import tenant_rls_statements

revision = "0011_content_artifacts"
down_revision = "0010_document_versions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "content_artifacts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column("extractor_name", sa.String(length=80), nullable=False),
        sa.Column("extractor_version", sa.String(length=40), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("extracted_text", sa.Text(), nullable=False),
        sa.Column(
            "blocks_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "organization_id",
            "workspace_id",
            "document_version_id",
            "id",
            name="uq_artifact_org_ws_ver_id",
        ),
        sa.ForeignKeyConstraint(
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
    op.create_index(
        "idx_content_artifacts_ver",
        "content_artifacts",
        ["organization_id", "document_version_id"],
    )

    op.execute(
        """
        ALTER TABLE public.document_versions
          ADD CONSTRAINT fk_ver_extracted_artifact
          FOREIGN KEY (extracted_artifact_id) REFERENCES public.content_artifacts (id)
          DEFERRABLE INITIALLY DEFERRED
        """
    )

    for stmt in tenant_rls_statements("content_artifacts"):
        op.execute(stmt)


def downgrade() -> None:
    op.execute("ALTER TABLE public.document_versions DROP CONSTRAINT IF EXISTS fk_ver_extracted_artifact")
    op.drop_index("idx_content_artifacts_ver", table_name="content_artifacts")
    op.drop_table("content_artifacts")
