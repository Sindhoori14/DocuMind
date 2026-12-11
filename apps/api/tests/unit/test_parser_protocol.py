"""Unit tests for ExtractedBlock protocol, canonical SHA-256, and ParserRegistry."""

from __future__ import annotations

import json

import pytest

from app.core.exceptions import DocuMindError
from app.ingestion.parsers.base import ExtractedBlock, ParseResult, ParserRegistry


class _StubParser:
    supported_types = frozenset({"txt"})
    parser_name = "stub"
    parser_version = "1.0.0"

    def parse(self, raw_bytes: bytes, *, filename: str = "") -> ParseResult:
        text = raw_bytes.decode("utf-8")
        return ParseResult(
            blocks=(
                ExtractedBlock(
                    block_index=0,
                    block_type="paragraph",
                    text=text,
                    char_start=0,
                    char_end=len(text),
                    metadata={"filename": filename},
                ),
            ),
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            page_count=1,
        )


def test_parse_result_deterministic_hash_and_registry() -> None:
    registry = ParserRegistry()
    registry.register(_StubParser())

    res1 = registry.parse("TXT", b"hello documind", filename="a.txt")
    res2 = registry.parse("txt", b"hello documind", filename="a.txt")
    assert res1.content_sha256 == res2.content_sha256
    assert res1.block_count == 1
    assert res1.char_count == 14

    decoded = json.loads(res1.to_snapshot_bytes().decode("utf-8"))
    assert decoded["blocks"][0]["text"] == "hello documind"

    with pytest.raises(DocuMindError) as exc:
        registry.parse("unknown", b"abc")
    assert exc.value.code == "UNSUPPORTED_DOC_TYPE"
