"""Unit and API tests for document listing, collections assignment, and manifest_epoch."""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.documents.models import Document, DocumentVersion


async def test_document_listing_versions_and_manifest_epoch_updates(
    api_client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "docapi@acme.io",
            "password": "StrongPassword!123",
            "full_name": "Doc Admin",
            "organization_name": "Doc API Org",
        },
    )
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    user_id = reg.json()["user"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    ws_resp = await api_client.post(
        "/api/v1/workspaces", headers=headers, json={"name": "Docs"}
    )
    ws = ws_resp.json()
    col = (
        await api_client.post(
            f"/api/v1/workspaces/{ws['id']}/collections",
            headers=headers,
            json={"name": "Contracts"},
        )
    ).json()

    from uuid import UUID

    async with db_session_factory() as session, session.begin():
        doc = Document(
            organization_id=UUID(org_id),
            workspace_id=UUID(ws["id"]),
            title="MSA Template",
            slug="msa-template",
            doc_type="pdf",
            created_by=UUID(user_id),
        )
        session.add(doc)
        await session.flush()
        ver = DocumentVersion(
            organization_id=UUID(org_id),
            workspace_id=UUID(ws["id"]),
            document_id=doc.id,
            version_number=1,
            storage_key=f"vault/{org_id}/{ws['id']}/{doc.id}/v1/msa",
            filename="msa.pdf",
            mime_type="application/pdf",
            file_size_bytes=1024,
            sha256_hash="c" * 64,
            lifecycle_status="DRAFT",
            uploaded_by=UUID(user_id),
        )
        session.add(ver)
        await session.flush()
        doc.current_version_id = ver.id
        doc_id = str(doc.id)

    upd = await api_client.put(
        f"/api/v1/documents/{doc_id}/collections",
        headers=headers,
        json={"collection_ids": [col["id"]]},
    )
    assert upd.status_code == 200
    assert upd.json()["manifest_epoch"] == 2

    listed = await api_client.get(
        f"/api/v1/workspaces/{ws['id']}/documents?collection_id={col['id']}",
        headers=headers,
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    vers = await api_client.get(f"/api/v1/documents/{doc_id}/versions", headers=headers)
    assert vers.status_code == 200
    assert len(vers.json()) == 1
