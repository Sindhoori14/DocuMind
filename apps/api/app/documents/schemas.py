"""Pydantic schemas for documents, versions, uploads, and ingestion status."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class DocumentVersionOut(BaseModel):
    id: UUID
    document_id: UUID
    version_number: int
    filename: str
    mime_type: str
    file_size_bytes: int
    sha256_hash: str
    page_count: int | None
    lifecycle_status: str
    error_message: str | None
    uploaded_by: UUID
    published_by: UUID | None
    published_at: datetime | None
    created_at: datetime


class DocumentOut(BaseModel):
    id: UUID
    organization_id: UUID
    workspace_id: UUID
    title: str
    slug: str
    doc_type: str
    visibility: str
    current_version_id: UUID | None
    published_version_id: UUID | None
    is_deleted: bool
    legal_hold: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class DocumentListOut(BaseModel):
    items: list[DocumentOut]
    total: int
    limit: int
    offset: int


class DocumentCollectionsUpdate(BaseModel):
    collection_ids: list[UUID]


class IngestionJobOut(BaseModel):
    id: UUID
    document_id: UUID
    document_version_id: UUID
    queue_name: str
    status: str
    attempts: int
    error_code: str | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class UploadInitRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=3, max_length=150)
    file_size_bytes: int = Field(gt=0)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    visibility: Literal["workspace", "restricted"] = "workspace"
    collection_ids: list[UUID] = Field(default_factory=list)
    document_id: UUID | None = None


class UploadInitResponse(BaseModel):
    document_id: UUID
    version_id: UUID
    version_number: int
    quarantine_key: str
    presigned_put_url: str
    expires_in_seconds: int


class UploadCompleteResponse(BaseModel):
    document_id: UUID
    version_id: UUID
    lifecycle_status: str
    sha256_hash: str
    file_size_bytes: int
    ingestion_job_id: UUID


class PublishVersionResponse(BaseModel):
    document_id: UUID
    version_id: UUID
    lifecycle_status: str
    published_version_id: UUID
    manifest_epoch: int
