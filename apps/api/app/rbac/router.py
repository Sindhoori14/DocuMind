"""RBAC management REST endpoints (roles and permissions)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import AuthPrincipal
from app.core.database import get_db_session
from app.core.exceptions import DocuMindError
from app.rbac.dependencies import require_org_permission
from app.rbac.models import Permission, Role, RolePermission
from app.rbac.service import bump_epochs_for_role_mutation, get_role_permissions
from app.workspaces.models import WorkspaceMembership

router = APIRouter(prefix="/roles", tags=["rbac"])


class RoleOut(BaseModel):
    id: UUID
    organization_id: UUID | None
    name: str
    scope: str
    is_system: bool
    permissions: list[str]


class CreateRoleRequest(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    scope: str = Field(pattern="^(org|workspace)$")
    permission_codes: list[str] = Field(default_factory=list)


class UpdateRolePermissionsRequest(BaseModel):
    permission_codes: list[str]


@router.get("", response_model=list[RoleOut])
async def list_roles(
    principal: AuthPrincipal = Depends(require_org_permission("org:read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[RoleOut]:
    assert principal.organization_id is not None
    roles = (
        await session.execute(
            select(Role).where(
                (Role.organization_id.is_(None))
                | (Role.organization_id == principal.organization_id)
            )
        )
    ).scalars().all()
    result: list[RoleOut] = []
    for role in roles:
        perms = sorted(await get_role_permissions(session, role.id))
        result.append(
            RoleOut(
                id=role.id,
                organization_id=role.organization_id,
                name=role.name,
                scope=role.scope,
                is_system=role.is_system,
                permissions=perms,
            )
        )
    return result


@router.post("", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
async def create_custom_role(
    payload: CreateRoleRequest,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> RoleOut:
    assert principal.organization_id is not None
    perms = (
        await session.execute(
            select(Permission).where(
                Permission.code.in_(payload.permission_codes),
                Permission.scope == payload.scope,
            )
        )
    ).scalars().all()
    if len(perms) != len(set(payload.permission_codes)):
        raise DocuMindError(
            status_code=400,
            code="INVALID_PERMISSIONS",
            message="One or more permission codes are invalid for the target role scope.",
        )

    role = Role(
        organization_id=principal.organization_id,
        name=payload.name.strip(),
        scope=payload.scope,
        is_system=False,
    )
    session.add(role)
    await session.flush()
    for perm in perms:
        session.add(RolePermission(role_id=role.id, permission_id=perm.id))
    await session.flush()
    return RoleOut(
        id=role.id,
        organization_id=role.organization_id,
        name=role.name,
        scope=role.scope,
        is_system=role.is_system,
        permissions=sorted(p.code for p in perms),
    )


@router.put("/{role_id}/permissions", response_model=RoleOut)
async def replace_role_permissions(
    role_id: UUID,
    payload: UpdateRolePermissionsRequest,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> RoleOut:
    assert principal.organization_id is not None
    role = (
        await session.execute(
            select(Role).where(
                Role.id == role_id,
                Role.organization_id == principal.organization_id,
                Role.is_system.is_(False),
            )
        )
    ).scalar_one_or_none()
    if role is None:
        raise DocuMindError(
            status_code=404,
            code="ROLE_NOT_FOUND",
            message="Custom organization role not found.",
        )

    perms = (
        await session.execute(
            select(Permission).where(
                Permission.code.in_(payload.permission_codes),
                Permission.scope == role.scope,
            )
        )
    ).scalars().all()
    if len(perms) != len(set(payload.permission_codes)):
        raise DocuMindError(
            status_code=400,
            code="INVALID_PERMISSIONS",
            message="One or more permission codes are invalid for this role scope.",
        )

    await session.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    for perm in perms:
        session.add(RolePermission(role_id=role.id, permission_id=perm.id))
    await bump_epochs_for_role_mutation(session, role)
    await session.flush()

    return RoleOut(
        id=role.id,
        organization_id=role.organization_id,
        name=role.name,
        scope=role.scope,
        is_system=role.is_system,
        permissions=sorted(p.code for p in perms),
    )


@router.delete("/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_custom_role(
    role_id: UUID,
    principal: AuthPrincipal = Depends(require_org_permission("org:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Delete an unused custom organization role."""
    assert principal.organization_id is not None
    role = (
        await session.execute(
            select(Role).where(
                Role.id == role_id,
                Role.organization_id == principal.organization_id,
                Role.is_system.is_(False),
            )
        )
    ).scalar_one_or_none()
    if role is None:
        raise DocuMindError(
            status_code=404,
            code="ROLE_NOT_FOUND",
            message="Custom organization role not found.",
        )

    in_use = (
        await session.execute(
            select(WorkspaceMembership.id).where(WorkspaceMembership.role_id == role.id)
        )
    ).first()
    if in_use is not None:
        raise DocuMindError(
            status_code=409,
            code="ROLE_IN_USE",
            message="Cannot delete a role that is still assigned to workspace members.",
        )

    await session.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    await session.delete(role)
    await session.flush()
