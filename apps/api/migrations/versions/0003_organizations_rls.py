"""Organizations, organization_memberships, and tenant RLS policies.

Revision ID: 0003_organizations_rls
Revises: 0002_users_auth
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.rls import tenant_rls_statements

revision = "0003_organizations_rls"
down_revision = "0002_users_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False, unique=True),
        sa.Column("org_perm_epoch", sa.BigInteger(), nullable=False, server_default=sa.text("1")),
        sa.Column("settings_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "organization_memberships",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("org_role", sa.String(length=32), nullable=False, server_default="member"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_org_member"),
        sa.CheckConstraint("org_role IN ('owner', 'admin', 'member')", name="ck_org_role"),
        sa.CheckConstraint("status IN ('active', 'suspended')", name="ck_org_member_status"),
    )
    op.create_index("idx_org_members_org", "organization_memberships", ["organization_id"])
    op.create_index("idx_org_members_user", "organization_memberships", ["user_id"])

    for stmt in tenant_rls_statements("organization_memberships"):
        op.execute(stmt)


def downgrade() -> None:
    op.drop_index("idx_org_members_user", table_name="organization_memberships")
    op.drop_index("idx_org_members_org", table_name="organization_memberships")
    op.drop_table("organization_memberships")
    op.drop_table("organizations")
