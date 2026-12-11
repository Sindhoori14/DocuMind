"""Byte-level file signature, ZIP-bomb, XML/XXE, and PDF structural validation (ADR-004)."""

from __future__ import annotations

import io
import zipfile

import defusedxml.ElementTree as DefusedET
from defusedxml import DefusedXmlException

from app.core.exceptions import DocuMindError

MAX_ARCHIVE_ENTRIES = 2000
MAX_UNCOMPRESSED_BYTES = 250 * 1024 * 1024
MAX_EXPANSION_RATIO = 20.0
MAX_PDF_PAGES = 1000
_NESTED_ARCHIVE_EXTS = (".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar")


def _fail_validation(code: str, message: str) -> DocuMindError:
    return DocuMindError(status_code=400, code=code, message=message)


def _validate_pdf_bytes(raw_bytes: bytes) -> int | None:
    if b"%PDF-" not in raw_bytes[:1024]:
        raise _fail_validation("INVALID_PDF_SIGNATURE", "File header is not a valid PDF.")
    if b"%%EOF" not in raw_bytes[-2048:]:
        raise _fail_validation("TRUNCATED_OR_INVALID_PDF", "PDF missing EOF structural marker.")

    import pdfplumber

    try:
        with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
            page_count = len(pdf.pages)
    except Exception as exc:
        raise _fail_validation("CORRUPT_PDF", f"Unable to parse PDF structure: {exc}") from exc

    if page_count <= 0:
        raise _fail_validation("EMPTY_PDF", "PDF contains zero pages.")
    if page_count > MAX_PDF_PAGES:
        raise _fail_validation(
            "PDF_PAGE_LIMIT_EXCEEDED",
            f"PDF exceeds maximum allowed page count ({MAX_PDF_PAGES}).",
        )
    return page_count


def _validate_ooxml_zip_bytes(raw_bytes: bytes, expected_doc_type: str) -> None:
    if not raw_bytes.startswith(b"PK\x03\x04"):
        raise _fail_validation("INVALID_OOXML_SIGNATURE", "File is not a valid OOXML archive.")

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile as exc:
        raise _fail_validation("CORRUPT_ARCHIVE", "Malformed OOXML ZIP container.") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise _fail_validation(
                "ARCHIVE_ENTRY_LIMIT_EXCEEDED",
                f"Archive exceeds maximum entry count ({MAX_ARCHIVE_ENTRIES}).",
            )

        total_uncompressed = 0
        names: list[str] = []
        for info in infos:
            lower = info.filename.lower()
            if ".." in lower.split("/") or lower.startswith("/"):
                raise _fail_validation("ARCHIVE_PATH_TRAVERSAL", "Archive contains unsafe path.")
            if lower.endswith(_NESTED_ARCHIVE_EXTS):
                raise _fail_validation(
                    "NESTED_ARCHIVE_BLOCKED",
                    "Nested compressed archives are not permitted.",
                )
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                raise _fail_validation(
                    "ARCHIVE_BOMB_DETECTED",
                    "Archive uncompressed size exceeds safety threshold.",
                )
            names.append(info.filename)

        compressed_total = max(1, len(raw_bytes))
        if (total_uncompressed / compressed_total) > MAX_EXPANSION_RATIO:
            raise _fail_validation(
                "ARCHIVE_EXPANSION_RATIO_EXCEEDED",
                "Archive compression ratio exceeds ZIP-bomb threshold.",
            )

        if "[Content_Types].xml" not in names:
            raise _fail_validation("INVALID_OOXML_STRUCTURE", "Missing [Content_Types].xml.")
        required_prefix = "word/" if expected_doc_type == "docx" else "xl/"
        if not any(name.startswith(required_prefix) for name in names):
            raise _fail_validation(
                "INVALID_OOXML_TYPE",
                f"Archive does not match expected {expected_doc_type.upper()} structure.",
            )

        # Validate XML parts safely against XXE / entity expansion
        for info in infos:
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
                    raise _fail_validation(
                        "UNSAFE_XML_DETECTED",
                        f"Unsafe XML construct blocked in {info.filename}.",
                    ) from exc
                except Exception as exc:
                    raise _fail_validation(
                        "MALFORMED_XML",
                        f"Malformed XML in {info.filename}: {exc}",
                    ) from exc


def _validate_text_bytes(raw_bytes: bytes) -> None:
    if b"\x00" in raw_bytes:
        raise _fail_validation("BINARY_CONTENT_IN_TEXT", "Binary NUL bytes detected in text file.")
    try:
        raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _fail_validation("INVALID_TEXT_ENCODING", "Text file must be valid UTF-8.") from exc


def validate_uploaded_bytes(*, doc_type: str, raw_bytes: bytes) -> int | None:
    """Validate quarantined file bytes strictly before promotion to vault (ADR-004)."""
    if doc_type == "pdf":
        return _validate_pdf_bytes(raw_bytes)
    if doc_type in {"docx", "xlsx"}:
        _validate_ooxml_zip_bytes(raw_bytes, doc_type)
        return None
    if doc_type in {"txt", "md", "csv"}:
        _validate_text_bytes(raw_bytes)
        return 1
    raise _fail_validation("UNSUPPORTED_DOC_TYPE", f"Unsupported document type: {doc_type}")
