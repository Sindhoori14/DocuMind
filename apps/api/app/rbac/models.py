"""Role, Permission, and RolePermission SQLAlchemy models."""

from __future__ import annotations

import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, TimestampMixin, UUIDv7PrimaryKeyMixin


class Permission(Base, UUIDv7PrimaryKeyMixin):
    """Granular capability identifier (e.g. document:read, workspace:manage)."""

    __tablename__ = "permissions"
    __table_args__ = (
        CheckConstraint("scope IN ('org', 'workspace')", name="ck_permission_scope"),
    )

    code: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)


class Role(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """System (organization_id IS NULL) or organization-custom role."""

    __tablename__ = "roles"
    __table_args__ = (
        CheckConstraint("scope IN ('org', 'workspace')", name="ck_role_scope"),
        UniqueConstraint(
            "organization_id",
            "name",
            "scope",
            name="uq_role_org_name_scope",
            postgresql_nulls_not_distinct=True,
        ),
        Index("idx_roles_org_scope", "organization_id", "scope"),
    )

    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class RolePermission(Base):
    """Many-to-many mapping between roles and permissions."""

    __tablename__ = "role_permissions"

    role_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("roles.id", ondelete="CASCADE"),
        primary_key=True,
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("permissions.id", ondelete="CASCADE"),
        primary_key=True,
    )
