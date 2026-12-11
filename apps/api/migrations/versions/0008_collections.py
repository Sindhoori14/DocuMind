"""Collections table with composite workspace/self FKs, NULLS NOT DISTINCT, and RLS.

Revision ID: 0008_collections
Revises: 0007_audit_outbox_deliveries
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.core.rls import tenant_rls_statements

revision = "0008_collections"
down_revision = "0007_audit_outbox_deliveries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "collections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("visibility", sa.String(length=32), nullable=False, server_default="workspace"),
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
        sa.UniqueConstraint("organization_id", "workspace_id", "id", name="uq_col_org_ws_id"),
        sa.CheckConstraint(
            "visibility IN ('workspace', 'restricted')",
            name="ck_collection_visibility",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workspace_id"],
            ["workspaces.organization_id", "workspaces.id"],
            name="fk_collection_workspace",
            ondelete="CASCADE",
        ),
    )
    op.execute(
        """
        ALTER TABLE public.collections
          ADD CONSTRAINT uq_collection_scope_name
          UNIQUE NULLS NOT DISTINCT (workspace_id, parent_id, name)
        """
    )
    op.execute(
        """
        ALTER TABLE public.collections
          ADD CONSTRAINT fk_collection_parent
          FOREIGN KEY (organization_id, workspace_id, parent_id)
          REFERENCES public.collections (organization_id, workspace_id, id)
          ON DELETE SET NULL (parent_id)
        """
    )
    op.create_index("idx_collections_org_ws", "collections", ["organization_id", "workspace_id"])

    for stmt in tenant_rls_statements("collections"):
        op.execute(stmt)


def downgrade() -> None:
    op.drop_index("idx_collections_org_ws", table_name="collections")
    op.drop_table("collections")
