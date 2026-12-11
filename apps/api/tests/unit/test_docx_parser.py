"""Unit tests for safe-XML DOCX parsing and interleaved table extraction."""

from __future__ import annotations

import io
import zipfile

import docx
import pytest

from app.core.exceptions import DocuMindError
from app.ingestion.parsers.docx_parser import DocxParser


def test_docx_parser_extracts_headings_paragraphs_and_tables_in_order() -> None:
    doc = docx.Document()
    doc.add_heading("Employee Handbook", level=1)
    doc.add_paragraph("Remote work policy overview.")
    doc.add_heading("Equipment Stipend", level=2)
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Item"
    table.cell(0, 1).text = "Limit"
    table.cell(1, 0).text = "Monitor"
    table.cell(1, 1).text = "$500"
    doc.add_paragraph("Receipts required within 30 days.")

    buf = io.BytesIO()
    doc.save(buf)

    res = DocxParser().parse(buf.getvalue(), filename="handbook.docx")
    assert [b.block_type for b in res.blocks] == [
        "heading",
        "paragraph",
        "heading",
        "table",
        "paragraph",
    ]
    assert res.blocks[1].section_path == "Employee Handbook"
    assert res.blocks[3].section_path == "Employee Handbook > Equipment Stipend"
    assert "| Item | Limit |" in res.blocks[3].text
    assert "| Monitor | $500 |" in res.blocks[3].text
    assert res.blocks[4].text == "Receipts required within 30 days."


def test_docx_parser_blocks_xxe_dtd_payload_before_parsing() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        zf.writestr(
            "word/document.xml",
            b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><doc/>',
        )

    with pytest.raises(DocuMindError) as exc:
        DocxParser().parse(buf.getvalue(), filename="evil.docx")
    assert exc.value.code == "UNSAFE_XML_DETECTED"
