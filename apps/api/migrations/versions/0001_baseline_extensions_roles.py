"""Baseline PostgreSQL extensions and pgvector >= 0.8.0 check.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-08
"""

from __future__ import annotations

from alembic import op

from app.core.rls import pgvector_min_version_sql

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    op.execute(pgvector_min_version_sql(0, 8))


def downgrade() -> None:
    # Extensions are shared at database level and retained on downgrade.
    pass
