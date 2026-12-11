"""Structure-aware TXT and Markdown parser with heading stacks and character offsets."""

from __future__ import annotations

import re

from app.core.exceptions import DocuMindError
from app.ingestion.parsers.base import ExtractedBlock, ParseResult

_ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^(```|~~~)")


class TextAndMarkdownParser:
    """Parse UTF-8 TXT and Markdown files into provenance-tracked ExtractedBlocks."""

    supported_types: frozenset[str] = frozenset({"txt", "md"})
    parser_name: str = "text_markdown"
    parser_version: str = "1.0.0"

    def parse(self, raw_bytes: bytes, *, filename: str = "") -> ParseResult:
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocuMindError(
                status_code=400,
                code="INVALID_TEXT_ENCODING",
                message="File content could not be decoded as UTF-8.",
            ) from exc

        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        is_markdown = filename.lower().endswith(".md") or any(
            _ATX_HEADING_RE.match(ln) for ln in normalized.splitlines()[:50]
        )

        blocks: list[ExtractedBlock] = []
        heading_stack: list[tuple[int, str]] = []
        lines = normalized.split("\n")

        offset = 0
        para_lines: list[str] = []
        para_start: int | None = None
        in_fence = False
        fence_lines: list[str] = []
        fence_start: int | None = None

        def _section_path() -> str | None:
            if not heading_stack:
                return None
            return " > ".join(title for _, title in heading_stack)

        def _flush_paragraph(end_offset: int) -> None:
            nonlocal para_lines, para_start
            if not para_lines or para_start is None:
                para_lines = []
                para_start = None
                return
            joined = "\n".join(para_lines).strip()
            if joined:
                blocks.append(
                    ExtractedBlock(
                        block_index=len(blocks),
                        block_type="paragraph",
                        text=joined,
                        section_path=_section_path(),
                        char_start=para_start,
                        char_end=end_offset,
                    )
                )
            para_lines = []
            para_start = None

        for idx, line in enumerate(lines):
            line_len = len(line)
            line_end = offset + line_len
            next_offset = line_end + (1 if idx < len(lines) - 1 else 0)

            if is_markdown and _FENCE_RE.match(line.strip()):
                if not in_fence:
                    _flush_paragraph(max(offset - 1, 0) if offset > 0 else 0)
                    in_fence = True
                    fence_start = offset
                    fence_lines = [line]
                else:
                    fence_lines.append(line)
                    code_text = "\n".join(fence_lines).strip()
                    blocks.append(
                        ExtractedBlock(
                            block_index=len(blocks),
                            block_type="code",
                            text=code_text,
                            section_path=_section_path(),
                            char_start=fence_start,
                            char_end=line_end,
                        )
                    )
                    in_fence = False
                    fence_lines = []
                    fence_start = None
                offset = next_offset
                continue

            if in_fence:
                fence_lines.append(line)
                offset = next_offset
                continue

            heading_match = _ATX_HEADING_RE.match(line) if is_markdown else None
            if heading_match:
                _flush_paragraph(max(offset - 1, 0) if offset > 0 else 0)
                level = len(heading_match.group(1))
                title = heading_match.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
                blocks.append(
                    ExtractedBlock(
                        block_index=len(blocks),
                        block_type="heading",
                        text=title,
                        section_path=_section_path(),
                        char_start=offset,
                        char_end=line_end,
                        metadata={"level": level},
                    )
                )
                offset = next_offset
                continue

            if not line.strip():
                _flush_paragraph(max(offset - 1, 0) if offset > 0 else 0)
            else:
                if para_start is None:
                    para_start = offset
                para_lines.append(line)

            offset = next_offset

        if in_fence and fence_lines and fence_start is not None:
            blocks.append(
                ExtractedBlock(
                    block_index=len(blocks),
                    block_type="code",
                    text="\n".join(fence_lines).strip(),
                    section_path=_section_path(),
                    char_start=fence_start,
                    char_end=len(normalized),
                )
            )
        _flush_paragraph(len(normalized))

        return ParseResult(
            blocks=tuple(blocks),
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            page_count=1,
        )
