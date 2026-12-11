"""Unit tests for TXT and Markdown structure-aware parser."""

from __future__ import annotations

from app.ingestion.parsers.text_parser import TextAndMarkdownParser


def test_markdown_heading_hierarchy_code_fence_and_offsets() -> None:
    parser = TextAndMarkdownParser()
    md_content = (
        "\ufeff# Security Policy\r\n"
        "\r\n"
        "All systems require MFA.\r\n"
        "\r\n"
        "## Access Control\r\n"
        "```bash\r\n"
        "# inside code fence\r\n"
        "export ENV=prod\r\n"
        "```\r\n"
        "Least privilege applies.\r\n"
    ).encode("utf-8")

    result = parser.parse(md_content, filename="policy.md")
    assert result.page_count == 1
    assert [b.block_type for b in result.blocks] == [
        "heading",
        "paragraph",
        "heading",
        "code",
        "paragraph",
    ]
    assert result.blocks[0].section_path == "Security Policy"
    assert result.blocks[1].section_path == "Security Policy"
    assert result.blocks[1].text == "All systems require MFA."
    assert result.blocks[2].section_path == "Security Policy > Access Control"
    assert result.blocks[3].block_type == "code"
    assert "# inside code fence" in result.blocks[3].text
    assert result.blocks[4].section_path == "Security Policy > Access Control"
    assert result.blocks[4].char_start is not None
    assert result.blocks[4].char_end is not None


def test_plain_txt_paragraphs_and_lf_offsets() -> None:
    parser = TextAndMarkdownParser()
    raw = b"First paragraph line 1\nFirst paragraph line 2\n\nSecond paragraph."
    result = parser.parse(raw, filename="readme.txt")
    assert result.block_count == 2
    assert result.blocks[0].block_type == "paragraph"
    assert result.blocks[0].char_start == 0
    assert result.blocks[1].text == "Second paragraph."
