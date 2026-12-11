"""Unit and API tests for two-stage quarantine-to-vault upload flow."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import get_db_session
from app.core.storage import get_storage_client
from app.main import create_app


class InMemoryStorageClient:
    """Deterministic fake ObjectStorageClient simulating S3/MinIO quarantine and vault."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def generate_presigned_put_url(
        self, key: str, *, content_type: str, expires_in_seconds: int = 900
    ) -> str:
        return f"https://fake-s3.local/put/{key}?ct={content_type}&exp={expires_in_seconds}"

    def generate_presigned_get_url(self, key: str, *, expires_in_seconds: int = 300) -> str:
        return f"https://fake-s3.local/get/{key}?exp={expires_in_seconds}"

    def head_object(self, key: str) -> dict[str, object]:
        if key not in self.objects:
            raise KeyError(key)
        return {"ContentLength": len(self.objects[key])}

    def read_object_prefix(self, key: str, num_bytes: int = 8192) -> bytes:
        return self.objects[key][:num_bytes]

    def read_object_bytes(self, key: str, *, max_bytes: int = 52_428_800) -> bytes:
        data = self.objects[key]
        if len(data) > max_bytes:
            raise ValueError("Exceeds max_bytes")
        return data

    def promote_to_vault(self, quarantine_key: str, vault_key: str) -> None:
        self.objects[vault_key] = self.objects.pop(quarantine_key)

    def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)


@pytest.fixture
async def upload_client(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[tuple[AsyncClient, InMemoryStorageClient]]:
    fake_storage = InMemoryStorageClient()
    app = create_app()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with db_session_factory() as session, session.begin():
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_storage_client] = lambda: fake_storage
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, fake_storage


async def test_quarantine_to_vault_promotion_and_download_guard(
    upload_client: tuple[AsyncClient, InMemoryStorageClient],
) -> None:
    client, storage = upload_client
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "uploader@acme.io",
            "password": "StrongPassword!123",
            "full_name": "Uploader",
            "organization_name": "Upload Org",
        },
    )
    token = reg.json()["access_token"]
    org_id = reg.json()["user"]["active_organization"]["id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": org_id}

    ws = (await client.post("/api/v1/workspaces", headers=headers, json={"name": "Vault"})).json()

    init_resp = await client.post(
        f"/api/v1/workspaces/{ws['id']}/documents/uploads/init",
        headers=headers,
        json={
            "filename": "handbook.txt",
            "mime_type": "text/plain",
            "file_size_bytes": 9999,  # Deliberately inaccurate client size
        },
    )
    assert init_resp.status_code == 201
    init_data = init_resp.json()
    q_key = init_data["quarantine_key"]
    assert q_key.startswith(f"quarantine/{org_id}/")

    # Download before vault promotion must be blocked
    early_dl = await client.get(
        f"/api/v1/documents/{init_data['document_id']}/download-url", headers=headers
    )
    assert early_dl.status_code == 409

    # Put actual bytes into quarantine storage
    actual_content = b"DocuMind Employee Handbook v1\nSection 1: Security."
    storage.objects[q_key] = actual_content

    comp_resp = await client.post(
        f"/api/v1/documents/{init_data['document_id']}/versions/{init_data['version_id']}/complete",
        headers=headers,
    )
    assert comp_resp.status_code == 200
    comp = comp_resp.json()
    assert comp["lifecycle_status"] == "PROCESSING"
    assert comp["file_size_bytes"] == len(actual_content)
    assert comp["sha256_hash"] == hashlib.sha256(actual_content).hexdigest()
    assert q_key not in storage.objects
    assert any(k.startswith(f"vault/{org_id}/{ws['id']}/") for k in storage.objects)

    dl_resp = await client.get(
        f"/api/v1/documents/{init_data['document_id']}/download-url", headers=headers
    )
    assert dl_resp.status_code == 200
    assert "vault/" in dl_resp.json()["download_url"]
