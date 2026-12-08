"""System permission catalog, default role seeder, and epoch-aware RBAC service."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.rbac.models import Permission, Role, RolePermission

SYSTEM_PERMISSIONS: list[tuple[str, str, str]] = [
    ("org:read", "org", "Read organization profile and member directory"),
    ("org:manage", "org", "Update organization settings, roles, and invitations"),
    ("audit:read", "org", "View organization audit logs"),
    ("audit:export", "org", "Export organization audit logs"),
    ("workspace:create", "org", "Create new workspaces in organization"),
    ("workspace:read", "workspace", "View workspace metadata and membership"),
    ("workspace:manage", "workspace", "Manage workspace settings and members"),
    ("document:read", "workspace", "Read published documents and collections"),
    ("document:read_drafts", "workspace", "Read draft and in-review document versions"),
    ("document:create", "workspace", "Upload documents and create collections"),
    ("document:publish_mvp", "workspace", "Single-step MVP document publish"),
    ("document:approve", "workspace", "Approve or reject documents in review"),
    ("document:delete", "workspace", "Soft-delete or archive documents"),
    ("rag:query", "workspace", "Query workspace knowledge via search and RAG"),
]

SYSTEM_ROLE_MATRIX: dict[tuple[str, str], list[str]] = {
    ("org_owner", "org"): [
        "org:read",
        "org:manage",
        "audit:read",
        "audit:export",
        "workspace:create",
    ],
    ("org_admin", "org"): [
        "org:read",
        "org:manage",
        "audit:read",
        "audit:export",
        "workspace:create",
    ],
    ("member", "org"): ["org:read"],
    ("ws_admin", "workspace"): [
        "workspace:read",
        "workspace:manage",
        "document:read",
        "document:read_drafts",
        "document:create",
        "document:publish_mvp",
        "document:approve",
        "document:delete",
        "rag:query",
    ],
    ("editor", "workspace"): [
        "workspace:read",
        "document:read",
        "document:read_drafts",
        "document:create",
        "document:delete",
        "rag:query",
    ],
    ("reviewer", "workspace"): [
        "workspace:read",
        "document:read",
        "document:read_drafts",
        "document:approve",
        "rag:query",
    ],
    ("viewer", "workspace"): [
        "workspace:read",
        "document:read",
        "rag:query",
    ],
}

ORG_ROLE_TO_SYSTEM_ROLE: dict[str, str] = {
    "owner": "org_owner",
    "admin": "org_admin",
    "member": "member",
}


async def seed_system_rbac(session: AsyncSession) -> None:
    """Idempotently seed system permissions and system roles."""
    perm_by_code: dict[str, Permission] = {}
    existing_perms = (await session.execute(select(Permission))).scalars().all()
    for perm in existing_perms:
        perm_by_code[perm.code] = perm

    for code, scope, desc in SYSTEM_PERMISSIONS:
        if code not in perm_by_code:
            perm = Permission(code=code, scope=scope, description=desc)
            session.add(perm)
            await session.flush()
            perm_by_code[code] = perm

    existing_roles = (
        await session.execute(select(Role).where(Role.organization_id.is_(None)))
    ).scalars().all()
    role_by_key = {(r.name, r.scope): r for r in existing_roles}

    for (role_name, scope), perm_codes in SYSTEM_ROLE_MATRIX.items():
        role = role_by_key.get((role_name, scope))
        if role is None:
            role = Role(organization_id=None, name=role_name, scope=scope, is_system=True)
            session.add(role)
            await session.flush()
            role_by_key[(role_name, scope)] = role

        current_links = set(
            (
                await session.execute(
                    select(RolePermission.permission_id).where(RolePermission.role_id == role.id)
                )
            )
            .scalars()
            .all()
        )
        for code in perm_codes:
            perm_id = perm_by_code[code].id
            if perm_id not in current_links:
                session.add(RolePermission(role_id=role.id, permission_id=perm_id))
    await session.flush()


async def get_role_permissions(session: AsyncSession, role_id: UUID) -> set[str]:
    """Return effective permission codes granted to a role."""
    stmt = (
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == role_id)
    )
    return set((await session.execute(stmt)).scalars().all())


async def get_org_role_permissions(session: AsyncSession, org_role: str) -> set[str]:
    """Return permission codes for an organization membership role ('owner', 'admin', 'member')."""
    sys_name = ORG_ROLE_TO_SYSTEM_ROLE.get(org_role)
    if sys_name is None:
        return set()
    role = (
        await session.execute(
            select(Role).where(
                Role.organization_id.is_(None),
                Role.name == sys_name,
                Role.scope == "org",
            )
        )
    ).scalar_one_or_none()
    if role is None:
        return set(SYSTEM_ROLE_MATRIX.get((sys_name, "org"), []))
    return await get_role_permissions(session, role.id)


async def bump_epochs_for_role_mutation(session: AsyncSession, role: Role) -> None:
    """Synchronously increment permission epochs when role_permissions change (ADR-012)."""
    from app.tenancy.models import Organization
    from app.workspaces.models import Workspace

    if role.scope == "workspace":
        if role.organization_id is not None:
            await session.execute(
                update(Workspace)
                .where(Workspace.organization_id == role.organization_id)
                .values(perm_epoch=Workspace.perm_epoch + 1)
            )
        else:
            await session.execute(update(Workspace).values(perm_epoch=Workspace.perm_epoch + 1))
    else:
        if role.organization_id is not None:
            await session.execute(
                update(Organization)
                .where(Organization.id == role.organization_id)
                .values(org_perm_epoch=Organization.org_perm_epoch + 1)
            )
        else:
            await session.execute(
                update(Organization).values(org_perm_epoch=Organization.org_perm_epoch + 1)
            )
