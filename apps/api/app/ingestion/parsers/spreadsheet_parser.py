"""XLSX and CSV parsers preserving sheet names, headers, and row-range provenance."""

from __future__ import annotations

import csv
import io
from typing import Any

import openpyxl

from app.core.exceptions import DocuMindError
from app.ingestion.parsers.base import ExtractedBlock, ParseResult

DEFAULT_ROWS_PER_BLOCK = 25


def _format_cell(val: Any) -> str:
    if val is None:
        return ""
    return " ".join(str(val).split())


def _rows_to_markdown(headers: list[str], data_rows: list[list[str]]) -> str:
    width = len(headers)
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in data_rows:
        padded = row + [""] * max(0, width - len(row))
        lines.append("| " + " | ".join(padded[:width]) + " |")
    return "\n".join(lines)


def _rows_to_blocks(
    raw_rows: list[tuple[int, list[str]]],
    *,
    sheet_name: str,
    starting_index: int,
    rows_per_block: int,
) -> list[ExtractedBlock]:
    non_empty = [(row_num, cells) for row_num, cells in raw_rows if any(c for c in cells)]
    if not non_empty:
        return []

    header_row_num, raw_headers = non_empty[0]
    headers = [h or f"col_{idx + 1}" for idx, h in enumerate(raw_headers)]
    data = non_empty[1:]
    if not data:
        md = _rows_to_markdown(headers, [])
        return [
            ExtractedBlock(
                block_index=starting_index,
                block_type="table",
                text=md,
                section_path=sheet_name,
                sheet_name=sheet_name,
                row_start=header_row_num,
                row_end=header_row_num,
                metadata={"headers": headers, "row_count": 0},
            )
        ]

    blocks: list[ExtractedBlock] = []
    for offset in range(0, len(data), rows_per_block):
        chunk = data[offset : offset + rows_per_block]
        row_start = chunk[0][0]
        row_end = chunk[-1][0]
        md = _rows_to_markdown(headers, [cells for _, cells in chunk])
        blocks.append(
            ExtractedBlock(
                block_index=starting_index + len(blocks),
                block_type="table",
                text=md,
                section_path=sheet_name,
                sheet_name=sheet_name,
                row_start=row_start,
                row_end=row_end,
                metadata={"headers": headers, "row_count": len(chunk)},
            )
        )
    return blocks


class SpreadsheetParser:
    """Parse XLSX (read_only, data_only) and CSV files with header & row provenance."""

    supported_types: frozenset[str] = frozenset({"xlsx", "csv"})
    parser_name: str = "openpyxl+csv"
    parser_version: str = str(getattr(openpyxl, "__version__", "3.1"))

    def __init__(self, *, rows_per_block: int = DEFAULT_ROWS_PER_BLOCK) -> None:
        self._rows_per_block = max(1, rows_per_block)

    def parse(self, raw_bytes: bytes, *, filename: str = "") -> ParseResult:
        is_csv = filename.lower().endswith(".csv") or not raw_bytes.startswith(b"PK\x03\x04")
        if is_csv:
            return self._parse_csv(raw_bytes, filename=filename)
        return self._parse_xlsx(raw_bytes)

    def _parse_csv(self, raw_bytes: bytes, *, filename: str) -> ParseResult:
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocuMindError(
                status_code=400,
                code="INVALID_CSV_ENCODING",
                message="CSV file must be valid UTF-8.",
            ) from exc

        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            reader = csv.reader(io.StringIO(text), dialect)
        except csv.Error:
            reader = csv.reader(io.StringIO(text))

        indexed_rows = [
            (idx + 1, [_format_cell(c) for c in row]) for idx, row in enumerate(reader)
        ]
        sheet_label = filename or "csv"
        blocks = _rows_to_blocks(
            indexed_rows,
            sheet_name=sheet_label,
            starting_index=0,
            rows_per_block=self._rows_per_block,
        )
        return ParseResult(
            blocks=tuple(blocks),
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            page_count=1,
        )

    def _parse_xlsx(self, raw_bytes: bytes) -> ParseResult:
        try:
            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        except Exception as exc:
            raise DocuMindError(
                status_code=400,
                code="INVALID_XLSX_STRUCTURE",
                message=f"Failed to read XLSX workbook: {exc}",
            ) from exc

        blocks: list[ExtractedBlock] = []
        try:
            sheet_count = len(wb.sheetnames)
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                indexed_rows = [
                    (idx + 1, [_format_cell(c) for c in row])
                    for idx, row in enumerate(ws.iter_rows(values_only=True))
                ]
                blocks.extend(
                    _rows_to_blocks(
                        indexed_rows,
                        sheet_name=sheet_name,
                        starting_index=len(blocks),
                        rows_per_block=self._rows_per_block,
                    )
                )
        finally:
            wb.close()

        return ParseResult(
            blocks=tuple(blocks),
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            page_count=max(1, sheet_count),
        )
