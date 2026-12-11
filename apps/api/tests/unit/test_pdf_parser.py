"""Unit tests for PDF parser provenance, repeating header suppression, and OCR detection."""

from __future__ import annotations

import pytest

from app.core.exceptions import DocuMindError
from app.ingestion.parsers.pdf_parser import PdfParser


def _build_minimal_pdf(pages_lines: list[list[str]]) -> bytes:
    """Construct a standards-compliant multi-page PDF 1.4 byte payload without external libs."""
    objects: list[bytes] = []
    # Obj 1: Catalog, Obj 2: Pages, Obj 3: Font
    page_obj_nums = [4 + i * 2 for i in range(len(pages_lines))]
    kids = " ".join(f"{n} 0 R" for n in page_obj_nums)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(pages_lines)} >>\nendobj\n".encode(
            "ascii"
        )
    )
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for i, lines in enumerate(pages_lines):
        page_num = 4 + i * 2
        content_num = page_num + 1
        stream_parts = ["BT", "/F1 12 Tf"]
        y = 740
        for line in lines:
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream_parts.append(f"1 0 0 1 72 {y} Tm ({safe}) Tj")
            y -= 24
        stream_parts.append("ET")
        stream_bytes = "\n".join(stream_parts).encode("latin-1")

        objects.append(
            f"{page_num} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_num} 0 R >>\n"
            f"endobj\n".encode("ascii")
        )
        objects.append(
            f"{content_num} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)


def test_pdf_parser_page_provenance_header_suppression_and_ocr_flag() -> None:
    pdf_bytes = _build_minimal_pdf(
        [
            ["ACME CONFIDENTIAL", "Chapter 1: Retention policy requires 7 years."],
            ["ACME CONFIDENTIAL", "Chapter 2: Encryption keys rotate annually."],
            ["ACME CONFIDENTIAL", "Chapter 3: Audit logs remain immutable forever."],
            [],  # Simulated scanned/blank page requiring OCR
        ]
    )
    res = PdfParser().parse(pdf_bytes, filename="policy.pdf")
    assert res.page_count == 4
    assert res.needs_ocr_pages == (4,)

    p1 = [b for b in res.blocks if b.page_number == 1]
    assert len(p1) == 1
    assert "ACME CONFIDENTIAL" not in p1[0].text
    assert "Retention policy requires 7 years." in p1[0].text
    assert p1[0].needs_ocr is False

    p4 = [b for b in res.blocks if b.page_number == 4]
    assert len(p4) == 1
    assert p4[0].block_type == "ocr_text"
    assert p4[0].needs_ocr is True


def test_pdf_parser_rejects_corrupt_payload() -> None:
    with pytest.raises(DocuMindError) as exc:
        PdfParser().parse(b"%PDF-1.4\ncorrupted-junk", filename="broken.pdf")
    assert exc.value.code == "INVALID_PDF_STRUCTURE"
