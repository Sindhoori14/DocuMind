"""DOCX parser with pre-parse defusedxml XXE/DTD protection and ordered block extraction."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import docx
from defusedxml import DefusedXmlException
from defusedxml import ElementTree as DefusedET
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core.exceptions import DocuMindError
from app.ingestion.parsers.base import ExtractedBlock, ParseResult


def _verify_docx_xml_parts(raw_bytes: bytes) -> None:
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile as exc:
        raise DocuMindError(
            status_code=400,
            code="CORRUPT_ARCHIVE",
            message="DOCX file is not a valid ZIP archive.",
        ) from exc

    with zf:
        for info in zf.infolist():
            if info.filename.lower().endswith((".xml", ".rels")):
                xml_bytes = zf.read(info.filename)
                try:
                    DefusedET.fromstring(
                        xml_bytes,
                        forbid_dtd=True,
                        forbid_entities=True,
                        forbid_external=True,
                    )
                except DefusedXmlException as exc:
                    raise DocuMindError(
                        status_code=400,
                        code="UNSAFE_XML_DETECTED",
                        message=f"Unsafe XML construct blocked in DOCX part {info.filename}.",
                    ) from exc
                except Exception as exc:
                    raise DocuMindError(
                        status_code=400,
                        code="MALFORMED_XML",
                        message=f"Malformed XML in DOCX part {info.filename}: {exc}",
                    ) from exc


def _heading_level(paragraph: Paragraph) -> int | None:
    style_name = (paragraph.style.name or "").strip().lower() if paragraph.style else ""
    if style_name.startswith("heading "):
        suffix = style_name.removeprefix("heading ").strip()
        if suffix.isdigit():
            return max(1, min(6, int(suffix)))
    if style_name == "title":
        return 1
    return None


def _table_to_markdown(table: Table) -> str:
    rows: list[list[str]] = []
    for row in table.rows:
        cells = [" ".join(cell.text.split()) for cell in row.cells]
        rows.append(cells)
    if not rows:
        return ""
    header = rows[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    for data_row in rows[1:]:
        padded = data_row + [""] * max(0, len(header) - len(data_row))
        lines.append("| " + " | ".join(padded[: len(header)]) + " |")
    return "\n".join(lines)


class DocxParser:
    """Extract headings, paragraphs, list items, and tables in authentic DOCX order."""

    supported_types: frozenset[str] = frozenset({"docx"})
    parser_name: str = "python-docx"
    parser_version: str = str(getattr(docx, "__version__", "1.1"))

    def parse(self, raw_bytes: bytes, *, filename: str = "") -> ParseResult:
        _ = filename
        _verify_docx_xml_parts(raw_bytes)
        document: Any = docx.Document(io.BytesIO(raw_bytes))

        blocks: list[ExtractedBlock] = []
        heading_stack: list[tuple[int, str]] = []

        def _section_path() -> str | None:
            if not heading_stack:
                return None
            return " > ".join(title for _, title in heading_stack)

        for child in document.element.body.iterchildren():
            if isinstance(child, CT_P):
                para = Paragraph(child, document)
                text = para.text.strip()
                if not text:
                    continue
                lvl = _heading_level(para)
                if lvl is not None:
                    while heading_stack and heading_stack[-1][0] >= lvl:
                        heading_stack.pop()
                    heading_stack.append((lvl, text))
                    blocks.append(
                        ExtractedBlock(
                            block_index=len(blocks),
                            block_type="heading",
                            text=text,
                            section_path=_section_path(),
                            metadata={"level": lvl},
                        )
                    )
                else:
                    style_name = (para.style.name or "").lower() if para.style else ""
                    btype = "list_item" if "list" in style_name else "paragraph"
                    blocks.append(
                        ExtractedBlock(
                            block_index=len(blocks),
                            block_type=btype,
                            text=text,
                            section_path=_section_path(),
                        )
                    )
            elif isinstance(child, CT_Tbl):
                tbl = Table(child, document)
                md = _table_to_markdown(tbl)
                if md:
                    blocks.append(
                        ExtractedBlock(
                            block_index=len(blocks),
                            block_type="table",
                            text=md,
                            section_path=_section_path(),
                            metadata={"row_count": len(tbl.rows)},
                        )
                    )

        return ParseResult(
            blocks=tuple(blocks),
            parser_name=self.parser_name,
            parser_version=self.parser_version,
        )
