"""Structured document parsers producing provenance-preserving ExtractedBlocks."""

from __future__ import annotations

from app.ingestion.parsers.base import ExtractedBlock, ParseResult, ParserRegistry
from app.ingestion.parsers.docx_parser import DocxParser
from app.ingestion.parsers.pdf_parser import PdfParser
from app.ingestion.parsers.spreadsheet_parser import SpreadsheetParser
from app.ingestion.parsers.text_parser import TextAndMarkdownParser


def build_default_parser_registry() -> ParserRegistry:
    """Create a ParserRegistry pre-registered for all supported enterprise file formats."""
    registry = ParserRegistry()
    registry.register(TextAndMarkdownParser())
    registry.register(DocxParser())
    registry.register(PdfParser())
    registry.register(SpreadsheetParser())
    return registry


__all__ = [
    "DocxParser",
    "ExtractedBlock",
    "ParseResult",
    "ParserRegistry",
    "PdfParser",
    "SpreadsheetParser",
    "TextAndMarkdownParser",
    "build_default_parser_registry",
]
