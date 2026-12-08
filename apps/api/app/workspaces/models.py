"""Workspace and WorkspaceMembership SQLAlchemy models with composite FKs (ADR-002/012)."""

from __future__ import annotations

import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, TenantMixin, TimestampMixin, UUIDv7PrimaryKeyMixin


class Workspace(Base, UUIDv7PrimaryKeyMixin, TenantMixin, TimestampMixin):
    """Department/team knowledge boundary with synchronous permission and manifest epochs."""

    __tablename__ = "workspaces"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_ws_org_id"),
        UniqueConstraint("organization_id", "slug", name="uq_ws_org_slug"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    require_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    perm_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    manifest_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)


class WorkspaceMembership(Base, UUIDv7PrimaryKeyMixin, TenantMixin, TimestampMixin):
    """Workspace membership enforcing org-membership and workspace ownership via composite FKs."""

    __tablename__ = "workspace_memberships"
    __table_args__ = (
        UniqueConstraint("organization_id", "workspace_id", "user_id", name="uq_ws_member"),
        ForeignKeyConstraint(
            ["organization_id", "workspace_id"],
            ["workspaces.organization_id", "workspaces.id"],
            name="fk_ws_member_workspace",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["organization_memberships.organization_id", "organization_memberships.user_id"],
            name="fk_ws_member_org_user",
            ondelete="CASCADE",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    role_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("roles.id", ondelete="RESTRICT"),
        nullable=False,
    )
