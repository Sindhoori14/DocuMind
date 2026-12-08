"""Pydantic schemas for organization and membership endpoints."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class OrganizationOut(BaseModel):
    id: UUID
    name: str
    slug: str
    org_perm_epoch: int
    settings_json: dict[str, Any]


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    settings_json: dict[str, Any] | None = None


class OrganizationMemberOut(BaseModel):
    id: UUID
    user_id: UUID
    email: str
    full_name: str
    org_role: str
    status: str


class OrganizationMemberUpdate(BaseModel):
    org_role: Literal["owner", "admin", "member"] | None = None
    status: Literal["active", "suspended"] | None = None
