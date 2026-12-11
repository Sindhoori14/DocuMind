"""Ingestion jobs table with 4-column composite FK to document_versions and RLS.

Revision ID: 0012_ingestion_jobs
Revises: 0011_content_artifacts
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.core.rls import tenant_rls_statements

revision = "0012_ingestion_jobs"
down_revision = "0011_content_artifacts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False, unique=True),
        sa.Column("queue_name", sa.String(length=64), nullable=False, server_default="ingestion_fast"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="ck_ingestion_job_status",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_ingestion_job_attempts"),
        sa.ForeignKeyConstraint(
            ["organization_id", "workspace_id", "document_id", "document_version_id"],
            [
                "document_versions.organization_id",
                "document_versions.workspace_id",
                "document_versions.document_id",
                "document_versions.id",
            ],
            name="fk_ingestion_job_version",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "idx_ingestion_jobs_org_ver",
        "ingestion_jobs",
        ["organization_id", "document_version_id"],
    )

    for stmt in tenant_rls_statements("ingestion_jobs"):
        op.execute(stmt)


def downgrade() -> None:
    op.drop_index("idx_ingestion_jobs_org_ver", table_name="ingestion_jobs")
    op.drop_table("ingestion_jobs")
