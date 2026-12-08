"""Unit tests for PyMuPDF text extraction and privacy metadata stripping."""

from __future__ import annotations

import fitz
import pytest

from backend.app.services.pdf_parser import (
    PdfParseError,
    parse_and_sanitize_pdf,
    strip_pdf_privacy_metadata,
)


def _build_sample_pdf(
    pages_text: list[str],
    *,
    author: str = "Secret Lab Author <secret@univ.edu>",
    creator: str = "Private TeX Workstation",
    title: str = "",
) -> bytes:
    doc = fitz.open()
    try:
        for content in pages_text:
            page = doc.new_page()
            if content:
                page.insert_text((72, 72), content)
        doc.set_metadata(
            {
                "title": title,
                "author": author,
                "creator": creator,
                "producer": "Internal Acrobat Build",
                "subject": "Confidential Draft",
                "keywords": "reviewer-deanonymization-clue",
            }
        )
        doc.set_xml_metadata(
            '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>'
            "<x:xmpmeta><rdf:RDF><dc:creator>Secret Lab Author</dc:creator></rdf:RDF></x:xmpmeta>"
            '<?xpacket end="w"?>'
        )
        return doc.tobytes()
    finally:
        doc.close()


def test_parse_and_strip_removes_author_and_xmp_from_binary_stream() -> None:
    raw_pdf = _build_sample_pdf(
        [
            "Under review as a conference paper at ICLR 2025\n"
            "GraphSparseFormer: Efficient Long-Context Reasoning\n"
            "Abstract\nWe outperform all existing baselines on LongBench.",
            "Section 4 Experiments\nTable 2 reports accuracy on LongBench-QA.",
        ]
    )
    assert b"Secret Lab Author" in raw_pdf

    parsed = parse_and_sanitize_pdf(raw_pdf, fallback_filename="submission_991.pdf")
    assert parsed.page_count == 2
    assert parsed.metadata_stripped is True
    assert "author" in parsed.stripped_fields
    assert "xmp_xml" in parsed.stripped_fields
    assert parsed.paper_title == "GraphSparseFormer: Efficient Long-Context Reasoning"
    assert "[Page 1]" in parsed.extracted_text
    assert "[Page 2]" in parsed.extracted_text
    assert "We outperform all existing baselines on LongBench." in parsed.extracted_text

    # Verify raw binary no longer leaks orphaned author string after garbage=4 compaction
    assert b"Secret Lab Author" not in parsed.sanitized_pdf_bytes

    check_doc = fitz.open(stream=parsed.sanitized_pdf_bytes, filetype="pdf")
    try:
        assert (check_doc.metadata or {}).get("author", "") == ""
        assert (check_doc.metadata or {}).get("creator", "") == ""
    finally:
        check_doc.close()


def test_rejects_non_pdf_and_blank_pdf() -> None:
    with pytest.raises(PdfParseError, match="有效的 PDF"):
        strip_pdf_privacy_metadata(b"not a pdf payload")

    blank_pdf = _build_sample_pdf(["", "   "])
    with pytest.raises(PdfParseError, match="未提取到有效文本"):
        parse_and_sanitize_pdf(blank_pdf)
