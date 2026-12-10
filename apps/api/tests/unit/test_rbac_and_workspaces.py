"""Tests for RBAC, custom roles, epoch bumps, and workspace memberships."""

from __future__ import annotations

from httpx import AsyncClient


async def test_workspace_creation_custom_role_and_epoch_bumps(api_client: AsyncClient) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "admin@corp.com",
            "password": "StrongPassword!123",
            "full_name": "Corp Admin",
            "organization_name": "Corp Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    # Create workspace
    ws_resp = await api_client.post(
        "/api/v1/workspaces",
        headers=headers,
        json={"name": "Legal & Compliance", "require_approval": True},
    )
    assert ws_resp.status_code == 201
    ws = ws_resp.json()
    assert ws["perm_epoch"] == 1

    # Create custom workspace role
    role_resp = await api_client.post(
        "/api/v1/roles",
        headers=headers,
        json={
            "name": "auditor",
            "scope": "workspace",
            "permission_codes": ["workspace:read", "document:read"],
        },
    )
    assert role_resp.status_code == 201
    role_id = role_resp.json()["id"]

    # Mutating workspace-scoped role_permissions must synchronously bump workspaces.perm_epoch
    upd_role = await api_client.put(
        f"/api/v1/roles/{role_id}/permissions",
        headers=headers,
        json={"permission_codes": ["workspace:read", "document:read", "rag:query"]},
    )
    assert upd_role.status_code == 200
    assert upd_role.json()["permissions"] == ["document:read", "rag:query", "workspace:read"]

    ws_after = await api_client.get(f"/api/v1/workspaces/{ws['id']}", headers=headers)
    assert ws_after.status_code == 200
    assert ws_after.json()["perm_epoch"] == 2


async def test_workspaces_and_members_pagination(api_client: AsyncClient) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "wspage@corp.com",
            "password": "StrongPassword!123",
            "full_name": "WS Page",
            "organization_name": "WS Page Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    for idx in range(3):
        resp = await api_client.post(
            "/api/v1/workspaces",
            headers=headers,
            json={"name": f"Workspace {idx}"},
        )
        assert resp.status_code == 201

    page1 = await api_client.get("/api/v1/workspaces?limit=2&offset=0", headers=headers)
    assert page1.status_code == 200
    assert len(page1.json()) == 2

    page2 = await api_client.get("/api/v1/workspaces?limit=2&offset=2", headers=headers)
    assert page2.status_code == 200
    assert len(page2.json()) == 1
