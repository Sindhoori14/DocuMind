"""Security tests for byte-level magic bytes, ZIP-bomb, XXE XML, and PDF structural checks."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.core.exceptions import DocuMindError
from app.documents.validation import validate_uploaded_bytes


def _make_ooxml_bytes(extra_files: dict[str, bytes], *, prefix: str = "word/") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        zf.writestr(f"{prefix}document.xml", b"<document/>")
        for name, data in extra_files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_spoofed_pdf_magic_bytes_rejected() -> None:
    with pytest.raises(DocuMindError) as exc:
        validate_uploaded_bytes(doc_type="pdf", raw_bytes=b"MZ\x90\x00not-a-pdf")
    assert exc.value.code == "INVALID_PDF_SIGNATURE"


def test_ooxml_xxe_dtd_blocked_by_defusedxml() -> None:
    xxe_payload = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b"<root>&xxe;</root>"
    )
    bad_docx = _make_ooxml_bytes({"word/evil.xml": xxe_payload})
    with pytest.raises(DocuMindError) as exc:
        validate_uploaded_bytes(doc_type="docx", raw_bytes=bad_docx)
    assert exc.value.code == "UNSAFE_XML_DETECTED"


def test_zip_bomb_expansion_ratio_rejected() -> None:
    highly_compressible = b"A" * (500 * 1024)
    bomb_docx = _make_ooxml_bytes({"word/big.txt": highly_compressible})
    with pytest.raises(DocuMindError) as exc:
        validate_uploaded_bytes(doc_type="docx", raw_bytes=bomb_docx)
    assert exc.value.code == "ARCHIVE_EXPANSION_RATIO_EXCEEDED"


def test_binary_nul_in_text_rejected() -> None:
    with pytest.raises(DocuMindError) as exc:
        validate_uploaded_bytes(doc_type="txt", raw_bytes=b"hello\x00world")
    assert exc.value.code == "BINARY_CONTENT_IN_TEXT"
