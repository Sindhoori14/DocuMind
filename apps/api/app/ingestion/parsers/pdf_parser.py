"""Digital PDF parser using PyMuPDF + pdfplumber with provenance, tables, and OCR detection."""

from __future__ import annotations

import io
from collections import Counter
from typing import Any

import pdfplumber

from app.core.exceptions import DocuMindError
from app.ingestion.parsers.base import ExtractedBlock, ParseResult

MIN_SCANNED_PAGE_CHARS = 20


def _table_rows_to_markdown(rows: list[list[str | None]]) -> str:
    cleaned = [[(" ".join((cell or "").split())) for cell in row] for row in rows if row]
    if not cleaned:
        return ""
    header = cleaned[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    for row in cleaned[1:]:
        padded = row + [""] * max(0, len(header) - len(row))
        lines.append("| " + " | ".join(padded[: len(header)]) + " |")
    return "\n".join(lines)


def _extract_pages_with_pymupdf(raw_bytes: bytes) -> list[str] | None:
    try:
        import fitz
    except (ImportError, OSError):
        return None

    doc: Any = fitz.open(stream=raw_bytes, filetype="pdf")
    try:
        pages: list[str] = []
        for page in doc:
            pages.append(str(page.get_text("text") or ""))
        return pages
    finally:
        doc.close()


def _detect_repeating_margin_lines(page_texts: list[str]) -> set[str]:
    if len(page_texts) < 3:
        return set()
    first_lines: Counter[str] = Counter()
    last_lines: Counter[str] = Counter()
    for text in page_texts:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if not lines:
            continue
        first_lines[lines[0]] += 1
        last_lines[lines[-1]] += 1
    threshold = max(3, len(page_texts) // 2 + 1)
    repeated = {ln for ln, cnt in first_lines.items() if cnt >= threshold}
    repeated.update(ln for ln, cnt in last_lines.items() if cnt >= threshold)
    return repeated


class PdfParser:
    """Parse digital PDFs into page-grounded blocks, tables, and OCR-needed page flags."""

    supported_types: frozenset[str] = frozenset({"pdf"})
    parser_name: str = "pymupdf+pdfplumber"
    parser_version: str = str(getattr(pdfplumber, "__version__", "0.11"))

    def parse(self, raw_bytes: bytes, *, filename: str = "") -> ParseResult:
        _ = filename
        if not raw_bytes.startswith(b"%PDF-"):
            raise DocuMindError(
                status_code=400,
                code="INVALID_PDF_SIGNATURE",
                message="Invalid PDF header.",
            )

        try:
            plumber_doc = pdfplumber.open(io.BytesIO(raw_bytes))
        except Exception as exc:
            raise DocuMindError(
                status_code=400,
                code="INVALID_PDF_STRUCTURE",
                message=f"Could not open PDF structure: {exc}",
            ) from exc

        try:
            fitz_texts = _extract_pages_with_pymupdf(raw_bytes)
            page_texts: list[str] = []
            page_tables: list[list[list[list[str | None]]]] = []

            for idx, page in enumerate(plumber_doc.pages):
                if fitz_texts is not None and idx < len(fitz_texts):
                    txt = fitz_texts[idx]
                else:
                    txt = str(page.extract_text() or "")
                page_texts.append(txt)
                tables = page.extract_tables() or []
                page_tables.append(tables)
        except DocuMindError:
            raise
        except Exception as exc:
            raise DocuMindError(
                status_code=400,
                code="INVALID_PDF_STRUCTURE",
                message=f"Failed reading PDF pages: {exc}",
            ) from exc
        finally:
            plumber_doc.close()

        repeated_lines = _detect_repeating_margin_lines(page_texts)
        blocks: list[ExtractedBlock] = []
        ocr_pages: list[int] = []

        for page_idx, raw_text in enumerate(page_texts):
            page_num = page_idx + 1
            filtered_lines = [
                ln.strip()
                for ln in raw_text.splitlines()
                if ln.strip() and ln.strip() not in repeated_lines
            ]
            cleaned_text = "\n".join(filtered_lines).strip()
            tables_for_page = page_tables[page_idx]

            table_char_count = 0
            for raw_tbl in tables_for_page:
                md = _table_rows_to_markdown(raw_tbl)
                if md:
                    table_char_count += len(md)
                    blocks.append(
                        ExtractedBlock(
                            block_index=len(blocks),
                            block_type="table",
                            text=md,
                            page_number=page_num,
                        )
                    )

            non_ws_len = len("".join(cleaned_text.split()))
            if non_ws_len + table_char_count < MIN_SCANNED_PAGE_CHARS:
                ocr_pages.append(page_num)
                blocks.append(
                    ExtractedBlock(
                        block_index=len(blocks),
                        block_type="ocr_text",
                        text=cleaned_text,
                        page_number=page_num,
                        needs_ocr=True,
                        metadata={"page_needs_ocr": True},
                    )
                )
            elif cleaned_text:
                blocks.append(
                    ExtractedBlock(
                        block_index=len(blocks),
                        block_type="paragraph",
                        text=cleaned_text,
                        page_number=page_num,
                    )
                )

        return ParseResult(
            blocks=tuple(blocks),
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            page_count=len(page_texts),
            needs_ocr_pages=tuple(ocr_pages),
        )
