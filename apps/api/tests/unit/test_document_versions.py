"""Unit tests for DocumentVersion state machine and terminal rejection semantics."""

from __future__ import annotations

import hashlib
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.models import User
from app.core.exceptions import DocuMindError
from app.core.security import hash_password
from app.documents.lifecycle import validate_version_transition
from app.documents.models import ContentArtifact, Document, DocumentVersion
from app.tenancy.models import Organization
from app.workspaces.models import Workspace


def test_allowed_and_blocked_version_transitions() -> None:
    validate_version_transition("UPLOADING", "QUARANTINED")
    validate_version_transition("QUARANTINED", "PROCESSING")
    validate_version_transition("PROCESSING", "DRAFT")
    validate_version_transition("DRAFT", "PUBLISHED")
    validate_version_transition("DRAFT", "IN_REVIEW")
    validate_version_transition("IN_REVIEW", "REJECTED")
    validate_version_transition("IN_REVIEW", "APPROVED")
    validate_version_transition("APPROVED", "PUBLISHED")
    validate_version_transition("PUBLISHED", "ARCHIVED")

    # Rejected is terminal (cannot return to DRAFT or IN_REVIEW or PUBLISHED)
    for forbidden in ("DRAFT", "IN_REVIEW", "APPROVED", "PUBLISHED"):
        with pytest.raises(DocuMindError) as exc:
            validate_version_transition("REJECTED", forbidden)
        assert exc.value.code == "INVALID_STATE_TRANSITION"

    # Cannot skip quarantine directly from UPLOADING to PUBLISHED
    with pytest.raises(DocuMindError):
        validate_version_transition("UPLOADING", "PUBLISHED")


async def test_content_artifact_linked_to_document_version(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    org_id, ws_id, user_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with db_session_factory() as session, session.begin():
        session.add(
            User(
                id=user_id,
                email=f"art-{user_id.hex[:6]}@corp.io",
                password_hash=hash_password("StrongPass!123"),
                full_name="Extractor",
            )
        )
        session.add(Organization(id=org_id, name="ArtOrg", slug=f"art-{org_id.hex[:6]}"))
        await session.flush()
        session.add(Workspace(id=ws_id, organization_id=org_id, name="Eng", slug="eng"))
        await session.flush()

        doc = Document(
            organization_id=org_id,
            workspace_id=ws_id,
            title="Runbook",
            slug="runbook",
            doc_type="md",
            created_by=user_id,
        )
        session.add(doc)
        await session.flush()

        ver = DocumentVersion(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc.id,
            version_number=1,
            storage_key=f"vault/{org_id}/{ws_id}/{doc.id}/v1/file",
            filename="runbook.md",
            mime_type="text/markdown",
            file_size_bytes=128,
            sha256_hash="a" * 64,
            lifecycle_status="PROCESSING",
            uploaded_by=user_id,
        )
        session.add(ver)
        await session.flush()

        text_body = "# Runbook\nRestart worker safely."
        artifact = ContentArtifact(
            organization_id=org_id,
            workspace_id=ws_id,
            document_id=doc.id,
            document_version_id=ver.id,
            extractor_name="text_parser",
            extractor_version="1.0.0",
            content_sha256=hashlib.sha256(text_body.encode()).hexdigest(),
            extracted_text=text_body,
            blocks_json=[{"text": text_body, "section_path": "Runbook"}],
            page_count=1,
        )
        session.add(artifact)
        await session.flush()

        ver.extracted_artifact_id = artifact.id
        ver.lifecycle_status = "DRAFT"
        await session.flush()

        saved = (
            await session.execute(
                select(ContentArtifact).where(ContentArtifact.document_version_id == ver.id)
            )
        ).scalar_one()
        assert saved.extractor_name == "text_parser"
        assert saved.blocks_json[0]["section_path"] == "Runbook"
