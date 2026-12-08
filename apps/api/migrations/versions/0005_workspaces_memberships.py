"""Workspaces, workspace_memberships, composite FKs, and role-scope trigger.

Revision ID: 0005_workspaces_memberships
Revises: 0004_rbac_permissions
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.core.rls import tenant_rls_statements

revision = "0005_workspaces_memberships"
down_revision = "0004_rbac_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspaces",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("require_approval", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("perm_epoch", sa.BigInteger(), nullable=False, server_default=sa.text("1")),
        sa.Column("manifest_epoch", sa.BigInteger(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "id", name="uq_ws_org_id"),
        sa.UniqueConstraint("organization_id", "slug", name="uq_ws_org_slug"),
    )
    op.create_index("idx_workspaces_org", "workspaces", ["organization_id"])

    op.create_table(
        "workspace_memberships",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), sa.ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "workspace_id", "user_id", name="uq_ws_member"),
        sa.ForeignKeyConstraint(
            ["organization_id", "workspace_id"],
            ["workspaces.organization_id", "workspaces.id"],
            name="fk_ws_member_workspace",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["organization_memberships.organization_id", "organization_memberships.user_id"],
            name="fk_ws_member_org_user",
            ondelete="CASCADE",
        ),
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_workspace_membership_role_scope()
        RETURNS TRIGGER AS $$
        DECLARE
          r_scope TEXT;
          r_org_id UUID;
        BEGIN
          SELECT scope, organization_id INTO r_scope, r_org_id FROM roles WHERE id = NEW.role_id;
          IF r_scope IS NULL THEN
            RAISE EXCEPTION 'Role % does not exist', NEW.role_id;
          END IF;
          IF r_scope <> 'workspace' THEN
            RAISE EXCEPTION 'Role % must have workspace scope', NEW.role_id;
          END IF;
          IF r_org_id IS NOT NULL AND r_org_id <> NEW.organization_id THEN
            RAISE EXCEPTION 'Role % belongs to a different organization', NEW.role_id;
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_ws_membership_role_scope
          BEFORE INSERT OR UPDATE ON workspace_memberships
          FOR EACH ROW EXECUTE FUNCTION enforce_workspace_membership_role_scope();
        """
    )

    for tbl in ("workspaces", "workspace_memberships"):
        for stmt in tenant_rls_statements(tbl):
            op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ws_membership_role_scope ON workspace_memberships")
    op.execute("DROP FUNCTION IF EXISTS enforce_workspace_membership_role_scope()")
    op.drop_table("workspace_memberships")
    op.drop_index("idx_workspaces_org", table_name="workspaces")
    op.drop_table("workspaces")
