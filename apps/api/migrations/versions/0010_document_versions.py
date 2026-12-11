"""Document versions table, deferrable doc pointers, immutability trigger, and RLS.

Revision ID: 0010_document_versions
Revises: 0009_documents
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.core.rls import tenant_rls_statements

revision = "0010_document_versions"
down_revision = "0009_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=150), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("extracted_artifact_id", sa.Uuid(), nullable=True),
        sa.Column(
            "lifecycle_status",
            sa.String(length=32),
            nullable=False,
            server_default="UPLOADING",
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "uploaded_by",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "published_by",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.UniqueConstraint("organization_id", "workspace_id", "id", name="uq_ver_org_ws_id"),
        sa.UniqueConstraint(
            "organization_id",
            "workspace_id",
            "document_id",
            "id",
            name="uq_ver_org_ws_doc_id",
        ),
        sa.UniqueConstraint("document_id", "version_number", name="uq_ver_doc_num"),
        sa.CheckConstraint("version_number >= 1", name="ck_ver_number_positive"),
        sa.CheckConstraint("file_size_bytes >= 0", name="ck_ver_size_nonneg"),
        sa.CheckConstraint(
            "lifecycle_status IN ("
            "'UPLOADING','QUARANTINED','PROCESSING','FAILED',"
            "'DRAFT','IN_REVIEW','REJECTED','APPROVED','PUBLISHED','ARCHIVED'"
            ")",
            name="ck_ver_lifecycle_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workspace_id", "document_id"],
            ["documents.organization_id", "documents.workspace_id", "documents.id"],
            name="fk_ver_document",
            ondelete="CASCADE",
        ),
    )
    op.create_index("idx_doc_versions_doc_status", "document_versions", ["document_id", "lifecycle_status"])
    op.create_index("idx_doc_versions_org_sha256", "document_versions", ["organization_id", "sha256_hash"])

    op.execute(
        """
        ALTER TABLE public.documents
          ADD CONSTRAINT fk_doc_current_version
          FOREIGN KEY (current_version_id) REFERENCES public.document_versions (id)
          DEFERRABLE INITIALLY DEFERRED
        """
    )
    op.execute(
        """
        ALTER TABLE public.documents
          ADD CONSTRAINT fk_doc_published_version
          FOREIGN KEY (published_version_id) REFERENCES public.document_versions (id)
          DEFERRABLE INITIALLY DEFERRED
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_finalized_version_content_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
          IF OLD.lifecycle_status IN (
            'DRAFT', 'IN_REVIEW', 'REJECTED', 'APPROVED', 'PUBLISHED', 'ARCHIVED'
          ) THEN
            IF NEW.version_number IS DISTINCT FROM OLD.version_number
               OR NEW.sha256_hash IS DISTINCT FROM OLD.sha256_hash
               OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
               OR NEW.filename IS DISTINCT FROM OLD.filename
               OR NEW.mime_type IS DISTINCT FROM OLD.mime_type
               OR NEW.file_size_bytes IS DISTINCT FROM OLD.file_size_bytes
               OR NEW.page_count IS DISTINCT FROM OLD.page_count
               OR NEW.extracted_artifact_id IS DISTINCT FROM OLD.extracted_artifact_id
            THEN
              RAISE EXCEPTION
                'Immutable content fields cannot be modified once document_version % is finalized (%)',
                OLD.id, OLD.lifecycle_status;
            END IF;
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_doc_version_content_immutable
          BEFORE UPDATE ON document_versions
          FOR EACH ROW EXECUTE FUNCTION prevent_finalized_version_content_mutation();
        """
    )

    for stmt in tenant_rls_statements("document_versions"):
        op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_doc_version_content_immutable ON document_versions")
    op.execute("DROP FUNCTION IF EXISTS prevent_finalized_version_content_mutation()")
    op.execute("ALTER TABLE public.documents DROP CONSTRAINT IF EXISTS fk_doc_published_version")
    op.execute("ALTER TABLE public.documents DROP CONSTRAINT IF EXISTS fk_doc_current_version")
    op.drop_index("idx_doc_versions_org_sha256", table_name="document_versions")
    op.drop_index("idx_doc_versions_doc_status", table_name="document_versions")
    op.drop_table("document_versions")
