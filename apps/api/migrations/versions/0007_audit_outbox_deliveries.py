"""Audit logs (insert-only), transactional outbox, and external deliveries.

Revision ID: 0007_audit_outbox_deliveries
Revises: 0006_invitations
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.rls import tenant_rls_statements

revision = "0007_audit_outbox_deliveries"
down_revision = "0006_invitations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=120), nullable=False),
        sa.Column("resource_type", sa.String(length=80), nullable=True),
        sa.Column("resource_id", sa.Uuid(), nullable=True),
        sa.Column("ip_address", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.String(length=512), nullable=True),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("idx_audit_logs_org_created", "audit_logs", ["organization_id", "created_at"])

    # Enforce append-only semantics for application runtime role
    op.execute("REVOKE UPDATE, DELETE, TRUNCATE ON public.audit_logs FROM documind_app")
    op.execute("GRANT SELECT, INSERT ON public.audit_logs TO documind_app")

    op.create_table(
        "outbox_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("aggregate_type", sa.String(length=80), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=120), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False, unique=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default=sa.text("10")),
        sa.Column("locked_by", sa.String(length=120), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organization_id", "id", name="uq_outbox_org_id"),
        sa.CheckConstraint(
            "status IN ('pending', 'claimed', 'published', 'dead_letter')",
            name="ck_outbox_status",
        ),
    )
    op.create_index(
        "idx_outbox_claimable",
        "outbox_events",
        ["next_attempt_at", "created_at"],
        postgresql_where=sa.text("status IN ('pending', 'claimed')"),
    )

    op.create_table(
        "processed_events",
        sa.Column("consumer_name", sa.String(length=120), primary_key=True),
        sa.Column("event_id", sa.Uuid(), primary_key=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "external_deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("outbox_event_id", sa.Uuid(), nullable=True),
        sa.Column("source_outbox_event_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=120), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("destination_id", sa.Uuid(), nullable=False),
        sa.Column("delivery_idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_http_status", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("locked_by", sa.String(length=120), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "source_outbox_event_id",
            "channel",
            "destination_id",
            name="uq_ext_deliv_source_dest",
        ),
        sa.CheckConstraint("channel IN ('email', 'slack', 'webhook')", name="ck_ext_deliv_channel"),
        sa.CheckConstraint(
            "status IN ('pending', 'in_progress', 'delivered', 'failed', 'dead_letter')",
            name="ck_ext_deliv_status",
        ),
        sa.CheckConstraint(
            "outbox_event_id IS NULL OR outbox_event_id = source_outbox_event_id",
            name="ck_ext_deliv_outbox_match",
        ),
    )
    # PostgreSQL 16 column-scoped ON DELETE SET NULL preserves delivery audit history on outbox prune (ADR-008)
    op.execute(
        """
        ALTER TABLE public.external_deliveries
          ADD CONSTRAINT fk_ext_deliv_outbox_org
          FOREIGN KEY (organization_id, outbox_event_id)
          REFERENCES public.outbox_events (organization_id, id)
          ON DELETE SET NULL (outbox_event_id)
        """
    )

    for tbl in ("audit_logs", "outbox_events", "external_deliveries"):
        for stmt in tenant_rls_statements(tbl):
            op.execute(stmt)


def downgrade() -> None:
    op.drop_table("external_deliveries")
    op.drop_table("processed_events")
    op.drop_index("idx_outbox_claimable", table_name="outbox_events")
    op.drop_table("outbox_events")
    op.drop_index("idx_audit_logs_org_created", table_name="audit_logs")
    op.drop_table("audit_logs")
