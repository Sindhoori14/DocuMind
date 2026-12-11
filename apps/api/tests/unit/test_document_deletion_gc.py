"""Unit tests for soft deletion, legal hold enforcement, and S3 object GC."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.models import AuditLog, OutboxEvent
from app.core.storage import ObjectStorageClient
from app.documents.models import Document, DocumentVersion
from app.documents.service import purge_deleted_documents_and_gc


class _FakeGCStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_bytes(self, key: str, data: bytes) -> None:
        self.objects[key] = data

    def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)


async def test_soft_delete_respects_legal_hold_and_gc_purges_vault_objects(
    api_client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    storage = _FakeGCStorage()

    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "gc-owner@acme.io",
            "password": "StrongPassword!123",
            "full_name": "GC Owner",
            "organization_name": "GC Org",
        },
    )
    token = reg.json()["access_token"]
    org_id = UUID(reg.json()["user"]["active_organization"]["id"])
    owner_id = UUID(reg.json()["user"]["id"])
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": str(org_id)}

    ws = (
        await api_client.post("/api/v1/workspaces", headers=headers, json={"name": "GC Space"})
    ).json()
    ws_id = UUID(ws["id"])

    vault_key_del = f"vault/{org_id}/{ws_id}/doc1/v1/old.txt"
    vault_key_hold = f"vault/{org_id}/{ws_id}/doc2/v1/held.txt"
    storage.put_bytes(vault_key_del, b"old content")
    storage.put_bytes(vault_key_hold, b"held content")

    async with db_session_factory() as session, session.begin():
        doc_del = Document(
            organization_id=org_id,
            workspace_id=ws_id,
            title="Deletable",
            slug="deletable-doc",
            doc_type="txt",
            created_by=owner_id,
        )
        doc_hold = Document(
            organization_id=org_id,
            workspace_id=ws_id,
            title="Legal Hold Doc",
            slug="held-doc",
            doc_type="txt",
            created_by=owner_id,
            legal_hold=True,
        )
        session.add_all([doc_del, doc_hold])
        await session.flush()
        session.add_all(
            [
                DocumentVersion(
                    organization_id=org_id,
                    workspace_id=ws_id,
                    document_id=doc_del.id,
                    version_number=1,
                    storage_key=vault_key_del,
                    filename="old.txt",
                    mime_type="text/plain",
                    file_size_bytes=11,
                    sha256_hash="a" * 64,
                    lifecycle_status="DRAFT",
                    uploaded_by=owner_id,
                ),
                DocumentVersion(
                    organization_id=org_id,
                    workspace_id=ws_id,
                    document_id=doc_hold.id,
                    version_number=1,
                    storage_key=vault_key_hold,
                    filename="held.txt",
                    mime_type="text/plain",
                    file_size_bytes=12,
                    sha256_hash="b" * 64,
                    lifecycle_status="DRAFT",
                    uploaded_by=owner_id,
                ),
            ]
        )
        doc_del_id = doc_del.id
        doc_hold_id = doc_hold.id

    held_resp = await api_client.delete(f"/api/v1/documents/{doc_hold_id}", headers=headers)
    assert held_resp.status_code == 409
    assert held_resp.json()["error"]["code"] == "DOCUMENT_UNDER_LEGAL_HOLD"

    del_resp = await api_client.delete(f"/api/v1/documents/{doc_del_id}", headers=headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["is_deleted"] is True
    assert del_resp.json()["manifest_epoch"] >= 2

    get_hidden = await api_client.get(f"/api/v1/documents/{doc_del_id}", headers=headers)
    assert get_hidden.status_code == 404

    storage_client = cast(ObjectStorageClient, storage)
    async with db_session_factory() as session, session.begin():
        purged_none = await purge_deleted_documents_and_gc(
            session,
            storage=storage_client,
            organization_id=org_id,
            retention_cutoff=datetime.now(UTC) - timedelta(days=30),
        )
        assert purged_none == 0

    async with db_session_factory() as session, session.begin():
        purged_count = await purge_deleted_documents_and_gc(
            session,
            storage=storage_client,
            organization_id=org_id,
            retention_cutoff=datetime.now(UTC) + timedelta(minutes=1),
        )
        assert purged_count == 1

    assert vault_key_del not in storage.objects
    assert vault_key_hold in storage.objects

    async with db_session_factory() as session:
        rem = (
            await session.execute(select(Document.id).where(Document.organization_id == org_id))
        ).scalars().all()
        assert rem == [doc_hold_id]
        actions = (
            await session.execute(select(AuditLog.action).where(AuditLog.organization_id == org_id))
        ).scalars().all()
        assert "document.soft_deleted" in actions
        assert "document.purged" in actions
        events = (
            await session.execute(
                select(OutboxEvent.event_type).where(OutboxEvent.organization_id == org_id)
            )
        ).scalars().all()
        assert "document.soft_deleted" in events
