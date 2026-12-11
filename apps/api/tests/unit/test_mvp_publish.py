"""Unit tests for MVP single-step document publishing, authorization, and archival."""

from __future__ import annotations

from uuid import UUID

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.models import AuditLog, OutboxEvent
from app.documents.models import Document, DocumentVersion
from app.rbac.models import Role
from app.tenancy.models import OrganizationMembership
from app.workspaces.models import WorkspaceMembership


async def test_mvp_publish_requires_permission_and_archives_prior_version(
    api_client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "pub-owner@acme.io",
            "password": "StrongPassword!123",
            "full_name": "Pub Owner",
            "organization_name": "Publish Org",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    org_id = UUID(reg.json()["user"]["active_organization"]["id"])
    owner_id = UUID(reg.json()["user"]["id"])
    owner_headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": str(org_id)}

    ws_resp = await api_client.post(
        "/api/v1/workspaces", headers=owner_headers, json={"name": "Pub Space"}
    )
    assert ws_resp.status_code == 201
    ws_id = UUID(ws_resp.json()["id"])

    viewer_reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "pub-viewer@acme.io",
            "password": "StrongPassword!123",
            "full_name": "Pub Viewer",
            "organization_name": "Viewer Other Org",
        },
    )
    assert viewer_reg.status_code == 201
    viewer_id = UUID(viewer_reg.json()["user"]["id"])
    viewer_headers = {
        "Authorization": f"Bearer {viewer_reg.json()['access_token']}",
        "X-Organization-ID": str(org_id),
    }

    async with db_session_factory() as session, session.begin():
        viewer_role = (
            await session.execute(
                select(Role).where(Role.name == "viewer", Role.scope == "workspace")
            )
        ).scalar_one()
        session.add(
            OrganizationMembership(
                organization_id=org_id,
                user_id=viewer_id,
                org_role="member",
            )
        )
        session.add(
            WorkspaceMembership(
                organization_id=org_id,
                workspace_id=ws_id,
                user_id=viewer_id,
                role_id=viewer_role.id,
            )
        )
        doc = Document(
            organization_id=org_id,
            workspace_id=ws_id,
            title="Policy",
            slug="policy-doc",
            doc_type="pdf",
            created_by=owner_id,
        )
        session.add(doc)
        await session.flush()
        v1 = DocumentVersion(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc.id,
            version_number=1,
            storage_key=f"vault/{org_id}/{ws_id}/{doc.id}/v1/policy.pdf",
            filename="policy.pdf",
            mime_type="application/pdf",
            file_size_bytes=1024,
            sha256_hash="a" * 64,
            lifecycle_status="DRAFT",
            uploaded_by=owner_id,
        )
        session.add(v1)
        await session.flush()
        doc.current_version_id = v1.id
        doc_id = doc.id
        v1_id = v1.id

    denied = await api_client.post(
        f"/api/v1/documents/{doc_id}/versions/{v1_id}/publish",
        headers=viewer_headers,
    )
    assert denied.status_code == 403

    pub1 = await api_client.post(
        f"/api/v1/documents/{doc_id}/versions/{v1_id}/publish",
        headers=owner_headers,
    )
    assert pub1.status_code == 200
    body1 = pub1.json()
    assert body1["lifecycle_status"] == "PUBLISHED"
    assert body1["published_version_id"] == str(v1_id)
    assert body1["manifest_epoch"] >= 2

    async with db_session_factory() as session, session.begin():
        v2 = DocumentVersion(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc_id,
            version_number=2,
            storage_key=f"vault/{org_id}/{ws_id}/{doc_id}/v2/policy.pdf",
            filename="policy-v2.pdf",
            mime_type="application/pdf",
            file_size_bytes=2048,
            sha256_hash="b" * 64,
            lifecycle_status="DRAFT",
            uploaded_by=owner_id,
        )
        session.add(v2)
        await session.flush()
        v2_id = v2.id

    pub2 = await api_client.post(
        f"/api/v1/documents/{doc_id}/versions/{v2_id}/publish",
        headers=owner_headers,
    )
    assert pub2.status_code == 200
    assert pub2.json()["published_version_id"] == str(v2_id)

    async with db_session_factory() as session:
        refreshed_v1 = (
            await session.execute(select(DocumentVersion).where(DocumentVersion.id == v1_id))
        ).scalar_one()
        refreshed_doc = (
            await session.execute(select(Document).where(Document.id == doc_id))
        ).scalar_one()
        assert refreshed_v1.lifecycle_status == "ARCHIVED"
        assert refreshed_doc.published_version_id == v2_id

        audit_actions = (
            await session.execute(
                select(AuditLog.action).where(AuditLog.organization_id == org_id)
            )
        ).scalars().all()
        assert "document.published" in audit_actions

        outbox_types = (
            await session.execute(
                select(OutboxEvent.event_type).where(OutboxEvent.organization_id == org_id)
            )
        ).scalars().all()
        assert "document.published" in outbox_types


async def test_mvp_publish_rejects_quarantined_version(
    api_client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "pub-q@acme.io",
            "password": "StrongPassword!123",
            "full_name": "Pub Q",
            "organization_name": "Quarantine Pub Org",
        },
    )
    token = reg.json()["access_token"]
    org_id = UUID(reg.json()["user"]["active_organization"]["id"])
    owner_id = UUID(reg.json()["user"]["id"])
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": str(org_id)}
    ws_resp = await api_client.post(
        "/api/v1/workspaces", headers=headers, json={"name": "Quarantine Space"}
    )
    assert ws_resp.status_code == 201
    ws_id = UUID(ws_resp.json()["id"])

    async with db_session_factory() as session, session.begin():
        doc = Document(
            organization_id=org_id,
            workspace_id=ws_id,
            title="Quarantined",
            slug="quarantined-doc",
            doc_type="pdf",
            created_by=owner_id,
        )
        session.add(doc)
        await session.flush()
        ver_q = DocumentVersion(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc.id,
            version_number=1,
            storage_key="quarantine/key/bad.pdf",
            filename="bad.pdf",
            mime_type="application/pdf",
            file_size_bytes=512,
            sha256_hash="c" * 64,
            lifecycle_status="QUARANTINED",
            uploaded_by=owner_id,
        )
        session.add(ver_q)
        await session.flush()
        doc_id = doc.id
        ver_id = ver_q.id

    res = await api_client.post(
        f"/api/v1/documents/{doc_id}/versions/{ver_id}/publish",
        headers=headers,
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
