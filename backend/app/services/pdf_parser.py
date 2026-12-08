"""PyMuPDF text extraction and privacy-identifying metadata stripping.

All MuPDF operations execute exclusively on a single dedicated worker thread
because MuPDF/PyMuPDF is not thread-safe across concurrent threads.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
import re

import pymupdf as fitz

SENSITIVE_METADATA_KEYS = (
    "author",
    "creator",
    "producer",
    "subject",
    "keywords",
    "creationDate",
    "modDate",
)

GENERIC_TITLE_PATTERNS = re.compile(
    r"^(untitled|microsoft word|latex|arxiv|document|paper|submission|main\.tex)$",
    re.IGNORECASE,
)

# Dedicated single-thread executor guaranteeing strict thread affinity & serialization for MuPDF.
_MUPDF_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pymupdf-worker")


class PdfParseError(ValueError):
    """Raised when an uploaded PDF cannot be safely parsed into non-empty text."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ParsedPage:
    page_number: int
    text: str
    char_start: int
    char_end: int


@dataclass(frozen=True)
class ParsedPdfDocument:
    paper_title: str
    page_count: int
    pages: tuple[ParsedPage, ...]
    extracted_text: str
    sanitized_pdf_bytes: bytes
    metadata_stripped: bool
    stripped_fields: tuple[str, ...]


def _clean_page_text(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _infer_title(meta_title: str, first_page_text: str, fallback_filename: str) -> str:
    candidate_meta = re.sub(r"\s+", " ", meta_title).strip()
    if candidate_meta and len(candidate_meta) >= 4 and not GENERIC_TITLE_PATTERNS.match(candidate_meta):
        return candidate_meta[:240]

    for raw_line in first_page_text.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if len(line) < 6 or len(line) > 220:
            continue
        lower = line.lower()
        if lower.startswith(
            ("under review as a conference paper", "anonymous authors", "abstract", "page ")
        ):
            continue
        return line

    stem = Path(fallback_filename).stem.strip() if fallback_filename else ""
    return stem[:240] if stem else "未命名上传论文"


def _collect_custom_info_keys(doc: fitz.Document) -> list[str]:
    try:
        trailer = doc.pdf_trailer() or ""
        match = re.search(r"/Info\s+(\d+)\s+0\s+R", trailer)
        if not match:
            return []
        info_xref = int(match.group(1))
        standard_upper = {
            "TITLE",
            "AUTHOR",
            "SUBJECT",
            "KEYWORDS",
            "CREATOR",
            "PRODUCER",
            "CREATIONDATE",
            "MODDATE",
            "TRAPPED",
        }
        custom: list[str] = []
        for key in doc.xref_get_keys(info_xref):
            if key.upper() not in standard_upper:
                custom.append(f"custom:{key}")
        return custom
    except Exception:
        return []


def _strip_object_level_metadata_streams(doc: fitz.Document) -> int:
    """Remove /Metadata (page/object XMP streams) and /PieceInfo from all PDF objects."""
    removed = 0
    try:
        xref_total = doc.xref_length()
    except Exception:
        return 0

    for xref in range(1, xref_total):
        for key in ("Metadata", "PieceInfo"):
            try:
                kind, val = doc.xref_get_key(xref, key)
                if kind != "null" and val != "null":
                    doc.xref_set_key(xref, key, "null")
                    removed += 1
            except Exception:
                continue
        try:
            obj_type = doc.xref_get_key(xref, "Type")
            if obj_type == ("name", "/Metadata"):
                if doc.xref_is_stream(xref):
                    doc.update_stream(xref, b"")
                doc.update_object(xref, "<<>>")
                removed += 1
        except Exception:
            continue
    return removed


def _strip_pdf_privacy_metadata_impl(
    pdf_bytes: bytes,
    max_pages: int | None = None,
) -> tuple[bytes, dict]:
    if not pdf_bytes or not pdf_bytes.lstrip().startswith(b"%PDF-"):
        raise PdfParseError("上传文件不是有效的 PDF 格式。")

    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise PdfParseError("无法解析该 PDF 文件，文件可能已损坏。") from exc

    try:
        if doc.needs_pass:
            raise PdfParseError("不支持加密或受密码保护的 PDF 文件，请上传公开未加密版本。")

        page_count = doc.page_count
        if max_pages is not None:
            if page_count < 1:
                raise PdfParseError("PDF 页数为 0，无法提取论文内容。")
            if page_count > max_pages:
                raise PdfParseError(
                    f"PDF 页数（{page_count} 页）超出单次核查上限（{max_pages} 页）。"
                )

        original_meta = dict(doc.metadata or {})
        stripped_fields: list[str] = []
        for key in SENSITIVE_METADATA_KEYS:
            val = (original_meta.get(key) or "").strip()
            if val:
                stripped_fields.append(key)

        stripped_fields.extend(_collect_custom_info_keys(doc))

        try:
            xml_meta = doc.get_xml_metadata() or ""
        except Exception:
            xml_meta = ""
        if xml_meta.strip():
            stripped_fields.append("xmp_xml")

        safe_title = (original_meta.get("title") or "").strip()
        # Reset the entire /Info dictionary first so arbitrary custom keys are removed.
        doc.set_metadata({})
        if safe_title:
            doc.set_metadata({"title": safe_title})
        try:
            doc.del_xml_metadata()
        except Exception:
            pass

        object_xmp_removed = _strip_object_level_metadata_streams(doc)
        if object_xmp_removed > 0:
            stripped_fields.append("page_or_object_xmp")

        sanitized_bytes = doc.tobytes(garbage=4, deflate=True, clean=True)
        return sanitized_bytes, {
            "metadata_stripped": True,
            "stripped_fields": stripped_fields,
        }
    finally:
        doc.close()


def strip_pdf_privacy_metadata(pdf_bytes: bytes) -> tuple[bytes, dict]:
    """Remove standard, custom /Info, catalog XMP, and page/object XMP metadata."""
    return _MUPDF_EXECUTOR.submit(_strip_pdf_privacy_metadata_impl, pdf_bytes, None).result()


def _parse_and_sanitize_pdf_impl(
    pdf_bytes: bytes,
    fallback_filename: str = "",
    max_pages: int = 200,
) -> ParsedPdfDocument:
    # Enforce max_pages BEFORE rewriting/compressing the PDF on the single worker thread
    sanitized_bytes, strip_summary = _strip_pdf_privacy_metadata_impl(
        pdf_bytes, max_pages=max_pages
    )

    try:
        doc = fitz.open(stream=sanitized_bytes, filetype="pdf")
    except Exception as exc:
        raise PdfParseError("PDF 脱敏后重读失败，请检查源文件格式。") from exc

    try:
        page_count = doc.page_count
        meta_title = (doc.metadata or {}).get("title") or ""
        pages: list[ParsedPage] = []
        chunks: list[str] = []
        cursor = 0
        first_non_empty_page_text = ""

        for index in range(page_count):
            raw_page_text = doc.load_page(index).get_text("text")
            cleaned = _clean_page_text(raw_page_text)
            if cleaned and not first_non_empty_page_text:
                first_non_empty_page_text = cleaned
            page_block = f"[Page {index + 1}]\n{cleaned}" if cleaned else f"[Page {index + 1}]"
            start = cursor
            end = start + len(page_block)
            pages.append(
                ParsedPage(
                    page_number=index + 1,
                    text=cleaned,
                    char_start=start,
                    char_end=end,
                )
            )
            chunks.append(page_block)
            cursor = end + 2

        if not first_non_empty_page_text:
            raise PdfParseError(
                "PDF 未提取到有效文本内容（可能为空白文档或纯扫描图片），请上传包含可选中文字的论文 PDF。"
            )

        extracted_text = "\n\n".join(chunks)
        paper_title = _infer_title(meta_title, first_non_empty_page_text, fallback_filename)
        return ParsedPdfDocument(
            paper_title=paper_title,
            page_count=page_count,
            pages=tuple(pages),
            extracted_text=extracted_text,
            sanitized_pdf_bytes=sanitized_bytes,
            metadata_stripped=bool(strip_summary["metadata_stripped"]),
            stripped_fields=tuple(strip_summary["stripped_fields"]),
        )
    finally:
        doc.close()


def parse_and_sanitize_pdf(
    pdf_bytes: bytes,
    fallback_filename: str = "",
    max_pages: int = 200,
) -> ParsedPdfDocument:
    """Extract structured page-indexed text and strip metadata on the serialized MuPDF thread."""
    return _MUPDF_EXECUTOR.submit(
        _parse_and_sanitize_pdf_impl,
        pdf_bytes,
        fallback_filename,
        max_pages,
    ).result()
