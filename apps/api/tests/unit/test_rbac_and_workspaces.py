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


async def test_workspace_create_and_update_record_audit_events(api_client: AsyncClient) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "wsaudit@corp.com",
            "password": "StrongPassword!123",
            "full_name": "WS Audit",
            "organization_name": "WS Audit Inc",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    user_id = reg.json()["user"]["id"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    ws = await api_client.post("/api/v1/workspaces", headers=headers, json={"name": "AuditWS"})
    assert ws.status_code == 201
    ws_id = ws.json()["id"]

    upd = await api_client.patch(
        f"/api/v1/workspaces/{ws_id}",
        headers=headers,
        json={"name": "AuditWS Renamed"},
    )
    assert upd.status_code == 200

    logs = await api_client.get("/api/v1/admin/audit-logs", headers=headers)
    assert logs.status_code == 200
    actions = {e["action"]: e for e in logs.json()}
    assert actions["workspace.created"]["actor_id"] == user_id
    assert actions["workspace.updated"]["actor_id"] == user_id
