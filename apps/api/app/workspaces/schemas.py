"""Pydantic schemas for workspace and workspace membership endpoints."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    slug: str | None = Field(default=None, min_length=2, max_length=120, pattern="^[a-z0-9-]+$")
    description: str | None = Field(default=None, max_length=1000)
    require_approval: bool = True


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=1000)
    require_approval: bool | None = None
    is_archived: bool | None = None


class WorkspaceOut(BaseModel):
    id: UUID
    organization_id: UUID
    name: str
    slug: str
    description: str | None
    is_archived: bool
    require_approval: bool
    perm_epoch: int
    manifest_epoch: int


class WorkspaceMemberAdd(BaseModel):
    user_id: UUID
    role_id: UUID


class WorkspaceMemberUpdate(BaseModel):
    role_id: UUID


class WorkspaceMemberOut(BaseModel):
    id: UUID
    workspace_id: UUID
    user_id: UUID
    email: str
    full_name: str
    role_id: UUID
    role_name: str
