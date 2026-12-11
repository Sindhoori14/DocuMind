"""Unit tests for XLSX/CSV structure-preserving parsers and full worker artifact pipeline."""

from __future__ import annotations

import io
import json
from typing import cast
from uuid import UUID

import openpyxl
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.storage import ObjectStorageClient
from app.documents.models import ContentArtifact, Document, DocumentVersion
from app.ingestion.models import IngestionJob
from app.ingestion.parsers import SpreadsheetParser, build_default_parser_registry
from app.ingestion.tasks import run_ingestion_job_in_tenant_tx


def _build_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Budgets"
    ws1.append(["Department", "Quarter", "Limit"])
    for i in range(1, 31):
        ws1.append([f"Dept-{i}", "Q1", i * 1000])

    ws2 = wb.create_sheet("Summary")
    ws2.append(["Region", "Status"])
    ws2.append(["US-East", "Approved"])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_xlsx_preserves_sheet_names_headers_and_row_ranges() -> None:
    parser = SpreadsheetParser(rows_per_block=20)
    res = parser.parse(_build_xlsx_bytes(), filename="budgets.xlsx")

    # 30 data rows split into 20 + 10 on Budgets, plus 1 block on Summary
    assert res.page_count == 2
    assert res.block_count == 3

    b0, b1, b2 = res.blocks
    assert b0.sheet_name == "Budgets"
    assert b0.row_start == 2
    assert b0.row_end == 21
    assert "| Department | Quarter | Limit |" in b0.text

    assert b1.sheet_name == "Budgets"
    assert b1.row_start == 22
    assert b1.row_end == 31
    assert "| Department | Quarter | Limit |" in b1.text

    assert b2.sheet_name == "Summary"
    assert b2.row_start == 2
    assert b2.row_end == 2
    assert "| US-East | Approved |" in b2.text


def test_csv_utf8_bom_and_header_preservation() -> None:
    raw = "\ufeffowner,policy,years\r\nSecurity,AuditLog,7\r\nLegal,Contracts,10\r\n".encode()
    res = build_default_parser_registry().parse("csv", raw, filename="retention.csv")
    assert res.block_count == 1
    assert "| owner | policy | years |" in res.blocks[0].text
    assert "| Security | AuditLog | 7 |" in res.blocks[0].text
    assert res.blocks[0].row_start == 2
    assert res.blocks[0].row_end == 3


class _FakeEndToEndStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def read_object_bytes(self, key: str, max_bytes: int | None = None) -> bytes:
        data = self.objects[key]
        return data[:max_bytes] if max_bytes is not None else data

    def put_object_bytes(
        self, key: str, data: bytes, *, content_type: str = "application/json"
    ) -> None:
        _ = content_type
        self.objects[key] = data


async def test_worker_end_to_end_persists_content_artifact_and_draft_state(
    api_client: AsyncClient,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    storage = _FakeEndToEndStorage()
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "e2e-ing@acme.io",
            "password": "StrongPassword!123",
            "full_name": "Ingestor",
            "organization_name": "E2E Ingest Org",
        },
    )
    org_id = UUID(reg.json()["user"]["active_organization"]["id"])
    user_id = UUID(reg.json()["user"]["id"])
    headers = {
        "Authorization": f"Bearer {reg.json()['access_token']}",
        "X-Organization-ID": str(org_id),
    }
    ws = (
        await api_client.post("/api/v1/workspaces", headers=headers, json={"name": "Ingest WS"})
    ).json()
    ws_id = UUID(ws["id"])

    async with db_session_factory() as session, session.begin():
        doc = Document(
            organization_id=org_id,
            workspace_id=ws_id,
            title="Budgets",
            slug="budgets-xlsx",
            doc_type="xlsx",
            created_by=user_id,
        )
        session.add(doc)
        await session.flush()
        vault_key = f"vault/{org_id}/{ws_id}/{doc.id}/v1/budgets.xlsx"
        xlsx_bytes = _build_xlsx_bytes()
        storage.objects[vault_key] = xlsx_bytes
        ver = DocumentVersion(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc.id,
            version_number=1,
            storage_key=vault_key,
            filename="budgets.xlsx",
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            file_size_bytes=len(xlsx_bytes),
            sha256_hash="f" * 64,
            lifecycle_status="QUARANTINED",
            uploaded_by=user_id,
        )
        session.add(ver)
        await session.flush()
        job = IngestionJob(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc.id,
            document_version_id=ver.id,
            idempotency_key=f"e2e:{ver.id}",
            queue_name="ingestion_fast",
            status="queued",
        )
        session.add(job)
        await session.flush()
        ver_id = ver.id
        job_id = job.id

    res = await run_ingestion_job_in_tenant_tx(
        organization_id=org_id,
        job_id=job_id,
        version_id=ver_id,
        session_factory=db_session_factory,
        storage=cast(ObjectStorageClient, storage),
    )
    assert res["status"] == "completed"

    async with db_session_factory() as session:
        v_done = (
            await session.execute(select(DocumentVersion).where(DocumentVersion.id == ver_id))
        ).scalar_one()
        assert v_done.lifecycle_status == "DRAFT"
        assert v_done.extracted_artifact_id is not None

        art = (
            await session.execute(
                select(ContentArtifact).where(ContentArtifact.id == v_done.extracted_artifact_id)
            )
        ).scalar_one()
        assert len(art.blocks_json) == 3
        assert art.blocks_json[0]["sheet_name"] == "Budgets"
        artifact_key = f"vault/{org_id}/{ws_id}/{doc.id}/v1/extracted.json"
        snapshot = json.loads(storage.objects[artifact_key].decode("utf-8"))
        assert len(snapshot["blocks"]) == 3
        assert snapshot["blocks"][0]["sheet_name"] == "Budgets"
