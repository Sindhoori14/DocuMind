"""ExtractedBlock protocol, ParseResult snapshot container, and ParserRegistry (ADR-005)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from app.core.exceptions import DocuMindError


@dataclass(frozen=True, slots=True)
class ExtractedBlock:
    """Normalized structural block with source provenance for downstream chunking."""

    block_index: int
    block_type: str
    text: str
    section_path: str | None = None
    page_number: int | None = None
    sheet_name: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    char_start: int | None = None
    char_end: int | None = None
    needs_ocr: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize block into a JSON-compatible dictionary."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ParseResult:
    """Immutable parser output ready to persist as a ContentArtifact JSON snapshot."""

    blocks: tuple[ExtractedBlock, ...]
    parser_name: str
    parser_version: str
    page_count: int | None = None
    needs_ocr_pages: tuple[int, ...] = ()

    @property
    def block_count(self) -> int:
        return len(self.blocks)

    @property
    def char_count(self) -> int:
        return sum(len(b.text) for b in self.blocks)

    def to_snapshot_bytes(self) -> bytes:
        """Produce deterministic canonical JSON bytes for ContentArtifact object storage."""
        payload = {
            "parser_name": self.parser_name,
            "parser_version": self.parser_version,
            "page_count": self.page_count,
            "needs_ocr_pages": list(self.needs_ocr_pages),
            "blocks": [b.to_dict() for b in self.blocks],
        }
        serialized = json.dumps(
            payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        return serialized.encode("utf-8")

    @property
    def content_sha256(self) -> str:
        """Compute deterministic SHA-256 checksum over the canonical snapshot."""
        return hashlib.sha256(self.to_snapshot_bytes()).hexdigest()


class DocumentParser(Protocol):
    """Protocol implemented by format-specific document extractors."""

    supported_types: frozenset[str]
    parser_name: str
    parser_version: str

    def parse(self, raw_bytes: bytes, *, filename: str = "") -> ParseResult:
        """Extract ordered provenance blocks from validated document bytes."""
        ...


class ParserRegistry:
    """Deterministic registry mapping doc_type strings to DocumentParser instances."""

    def __init__(self) -> None:
        self._parsers: dict[str, DocumentParser] = {}

    def register(self, parser: DocumentParser) -> None:
        """Register a parser for each document type it supports."""
        for doc_type in parser.supported_types:
            self._parsers[doc_type.lower()] = parser

    def get(self, doc_type: str) -> DocumentParser:
        """Resolve parser for doc_type or fail cleanly with UNSUPPORTED_DOC_TYPE."""
        parser = self._parsers.get(doc_type.lower())
        if parser is None:
            raise DocuMindError(
                status_code=400,
                code="UNSUPPORTED_DOC_TYPE",
                message=f"No parser registered for document type: {doc_type}",
            )
        return parser

    def parse(self, doc_type: str, raw_bytes: bytes, *, filename: str = "") -> ParseResult:
        """Delegate parsing to the registered parser for doc_type."""
        return self.get(doc_type).parse(raw_bytes, filename=filename)
