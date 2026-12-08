"""RBAC roles, permissions, role_permissions, and system seeds.

Revision ID: 0004_rbac_permissions
Revises: 0003_organizations_rls
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_rbac_permissions"
down_revision = "0003_organizations_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "permissions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("code", sa.String(length=100), nullable=False, unique=True),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.CheckConstraint("scope IN ('org', 'workspace')", name="ck_permission_scope"),
    )

    op.create_table(
        "roles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("scope IN ('org', 'workspace')", name="ck_role_scope"),
        sa.UniqueConstraint(
            "organization_id",
            "name",
            "scope",
            name="uq_role_org_name_scope",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("idx_roles_org_scope", "roles", ["organization_id", "scope"])

    op.create_table(
        "role_permissions",
        sa.Column("role_id", sa.Uuid(), sa.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column(
            "permission_id",
            sa.Uuid(),
            sa.ForeignKey("permissions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )

    op.execute("ALTER TABLE public.roles ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.roles FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY roles_select_policy ON public.roles FOR SELECT "
        "USING (organization_id IS NULL OR organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)"
    )
    op.execute(
        "CREATE POLICY roles_write_policy ON public.roles FOR ALL "
        "USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid) "
        "WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)"
    )


def downgrade() -> None:
    op.drop_table("role_permissions")
    op.drop_index("idx_roles_org_scope", table_name="roles")
    op.drop_table("roles")
    op.drop_table("permissions")
