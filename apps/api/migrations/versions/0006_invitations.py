"""Invitations table with RLS.

Revision ID: 0006_invitations
Revises: 0005_workspaces_memberships
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.rls import tenant_rls_statements

revision = "0006_invitations"
down_revision = "0005_workspaces_memberships"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column("org_role", sa.String(length=32), nullable=False, server_default="member"),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column(
            "invited_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("org_role IN ('owner', 'admin', 'member')", name="ck_invite_org_role"),
        sa.CheckConstraint("status IN ('pending', 'accepted', 'revoked', 'expired')", name="ck_invite_status"),
    )
    op.create_index("idx_invitations_org", "invitations", ["organization_id"])
    op.create_index("idx_invitations_email", "invitations", ["email"])

    for stmt in tenant_rls_statements("invitations"):
        op.execute(stmt)


def downgrade() -> None:
    op.drop_index("idx_invitations_email", table_name="invitations")
    op.drop_index("idx_invitations_org", table_name="invitations")
    op.drop_table("invitations")
