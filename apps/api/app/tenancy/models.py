"""Organization and OrganizationMembership SQLAlchemy models."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, TenantMixin, TimestampMixin, UUIDv7PrimaryKeyMixin


class Organization(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Top-level multi-tenant boundary with synchronous org_perm_epoch (ADR-002/012)."""

    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(150), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    org_perm_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    settings_json: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
    )


class OrganizationMembership(Base, UUIDv7PrimaryKeyMixin, TenantMixin, TimestampMixin):
    """Membership linking a global user to an organization."""

    __tablename__ = "organization_memberships"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_org_member"),
        CheckConstraint("org_role IN ('owner', 'admin', 'member')", name="ck_org_role"),
        CheckConstraint("status IN ('active', 'suspended')", name="ck_org_member_status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    org_role: Mapped[str] = mapped_column(String(32), nullable=False, default="member")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
