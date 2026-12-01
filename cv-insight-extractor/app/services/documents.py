"""Validate uploaded files and turn them into plain text."""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

from app.config import settings
from app.errors import APIError
from app.services.text import normalize_text

_ALLOWED_EXTENSIONS = {"", ".pdf", ".docx", ".txt"}
_IMAGE_EXTENSIONS = {
    ".bmp",
    ".gif",
    ".heic",
    ".jpeg",
    ".jpg",
    ".png",
    ".tif",
    ".tiff",
    ".webp",
}
_IMAGE_MAGIC = (
    b"\xff\xd8\xff",  # JPEG
    b"\x89PNG\r\n\x1a\n",  # PNG
    b"GIF87a",
    b"GIF89a",
    b"BM",  # BMP
    b"II*\x00",  # TIFF
    b"MM\x00*",  # TIFF
)
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


@dataclass
class ExtractedDocument:
    filename: str
    text: str
    format: str
    pages: int | None
    size_bytes: int
    warnings: list[str] = field(default_factory=list)


def _suffix(filename: str) -> str:
    return Path(filename).suffix.lower()


def _looks_like_docx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return "word/document.xml" in archive.namelist()
    except (zipfile.BadZipFile, OSError):
        return False


def detect_format(filename: str, data: bytes) -> str:
    """Detect the real format from content, using the extension as a guard."""
    if not data:
        raise APIError(
            400,
            "empty_file",
            "The uploaded file is empty.",
            hints=["Choose a resume file that contains data."],
        )

    suffix = _suffix(filename)
    head = data[:2048]

    if b"%PDF-" in head[:1024]:
        return "pdf"

    if data.startswith(b"PK\x03\x04"):
        if _looks_like_docx(data):
            return "docx"
        if suffix == ".docx":
            raise APIError(
                422,
                "corrupt_document",
                "The .docx file is not a valid Word document.",
                hints=["Open the file in Word, save it again as .docx, and retry."],
            )
        raise APIError(
            415,
            "unsupported_file_type",
            "The uploaded file is a ZIP archive, not a resume document.",
            hints=["Upload a PDF, DOCX, or plain-text resume."],
        )

    if data.startswith(_OLE_MAGIC) or suffix == ".doc":
        raise APIError(
            415,
            "legacy_doc_unsupported",
            "Legacy .doc files are not supported.",
            hints=["Save the document as .docx or PDF, then upload it again."],
        )

    if data.startswith(b"{\\rtf"):
        raise APIError(
            415,
            "unsupported_file_type",
            "RTF files are not supported.",
            hints=["Save the document as .docx or PDF, then upload it again."],
        )

    if head.startswith(_IMAGE_MAGIC) or suffix in _IMAGE_EXTENSIONS:
        raise APIError(
            415,
            "unsupported_file_type",
            "Image uploads are not supported.",
            hints=[
                "This service reads text, not images or screenshots.",
                "If your resume is a scan, export a text-based PDF or DOCX version.",
            ],
        )

    if suffix == ".pdf":
        raise APIError(
            415,
            "invalid_file",
            "The uploaded .pdf does not contain a valid PDF header.",
            hints=["The file may be mislabeled or corrupted. Re-export it as PDF."],
        )

    if suffix == ".docx":
        raise APIError(
            415,
            "invalid_file",
            "The uploaded .docx does not look like a valid Word document.",
            hints=["Open the file in Word, save it again as .docx, and retry."],
        )

    if suffix not in _ALLOWED_EXTENSIONS:
        raise APIError(
            415,
            "unsupported_file_type",
            f"Files with the '{suffix}' extension are not supported.",
            hints=["Upload a PDF, DOCX, or plain-text (.txt) resume."],
        )

    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise APIError(
            415,
            "unsupported_file_type",
            "The uploaded file appears to be binary, not text.",
            hints=["Upload a PDF, DOCX, or plain-text (.txt) resume."],
        )

    return "txt"


def _decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _assert_readable_text(text: str) -> None:
    if not text.strip():
        return
    control = sum(
        1
        for char in text
        if unicodedata.category(char) == "Cc" and char not in "\n\r\t"
    )
    if control / max(len(text), 1) > 0.02:
        raise APIError(
            415,
            "unsupported_file_type",
            "The uploaded file does not contain readable text.",
            hints=["Upload a PDF, DOCX, or plain-text (.txt) resume."],
        )


def _extract_pdf(data: bytes) -> tuple[str, int, list[str]]:
    warnings: list[str] = []
    try:
        reader = PdfReader(io.BytesIO(data))

        if reader.is_encrypted:
            try:
                result = reader.decrypt("")
            except Exception:
                result = None
            if result is None or getattr(result, "value", result) == 0:
                raise APIError(
                    422,
                    "encrypted_pdf",
                    "The PDF is password-protected, so it cannot be read.",
                    hints=["Remove the password or export an unlocked copy, then retry."],
                )

        pages = list(reader.pages)
        page_texts: list[str] = []
        empty_pages = 0
        for page in pages:
            try:
                page_text = page.extract_text() or ""
            except Exception:
                page_text = ""
            if not page_text.strip():
                empty_pages += 1
            page_texts.append(page_text)
    except APIError:
        raise
    except Exception as exc:
        raise APIError(
            422,
            "corrupt_document",
            "The PDF could not be read. It may be corrupted.",
            hints=["Try re-exporting the resume as PDF and upload it again."],
        ) from exc

    text = "\n\n".join(page_texts)
    if not text.strip():
        raise APIError(
            422,
            "no_extractable_text",
            "No selectable text was found in the PDF.",
            hints=[
                "The file may be a scanned or image-only PDF.",
                "Upload a DOCX/TXT version, or export a text-based PDF.",
            ],
        )

    if empty_pages:
        warnings.append(
            f"{empty_pages} of {len(pages)} PDF page(s) contained no extractable text; "
            "content on those pages will be missing."
        )

    return text, len(pages), warnings


def _iter_docx_blocks(document: Document):
    """Yield paragraphs and table rows in their original document order."""
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            paragraph = Paragraph(child, document)
            text = paragraph.text.strip()
            if text:
                yield text
        elif child.tag == qn("w:tbl"):
            table = Table(child, document)
            for row in table.rows:
                cells: list[str] = []
                seen_cells: set[int] = set()
                for cell in row.cells:
                    identity = id(cell._tc)
                    if identity in seen_cells:
                        continue
                    seen_cells.add(identity)
                    cell_text = re.sub(r"\s+", " ", cell.text).strip()
                    if cell_text:
                        cells.append(cell_text)
                if cells:
                    yield " | ".join(cells)


def _docx_textboxes(document: Document) -> list[str]:
    lines: list[str] = []
    for textbox in document.element.body.iter(qn("w:txbxContent")):
        for paragraph in textbox.iter(qn("w:p")):
            text = "".join(node.text or "" for node in paragraph.iter(qn("w:t")))
            text = re.sub(r"\s+", " ", text).strip()
            if text:
                lines.append(text)
    return lines


def _extract_docx(data: bytes) -> tuple[str, None, list[str]]:
    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:
        raise APIError(
            422,
            "corrupt_document",
            "The Word document could not be read. It may be corrupted.",
            hints=["Open it in Word, save it again as .docx, and retry."],
        ) from exc

    try:
        parts = list(_iter_docx_blocks(document))

        # Many resume templates place content in text boxes, which python-docx's
        # paragraph API does not expose. Append any unique text-box lines.
        existing = set(parts)
        for line in _docx_textboxes(document):
            if line not in existing:
                parts.append(line)
                existing.add(line)
    except Exception as exc:
        raise APIError(
            422,
            "corrupt_document",
            "The Word document contains unreadable content.",
            hints=["Open it in Word, save it again as .docx, and retry."],
        ) from exc

    text = "\n".join(parts)
    if not text.strip():
        raise APIError(
            422,
            "no_extractable_text",
            "No text was found in the Word document.",
            hints=["Make sure the resume contains text, then save it again as .docx."],
        )
    return text, None, []


def extract_document(filename: str, data: bytes) -> ExtractedDocument:
    fmt = detect_format(filename, data)
    warnings: list[str] = []

    if fmt == "pdf":
        text, pages, pdf_warnings = _extract_pdf(data)
        warnings.extend(pdf_warnings)
    elif fmt == "docx":
        text, pages, docx_warnings = _extract_docx(data)
        warnings.extend(docx_warnings)
    else:
        text = _decode_text(data)
        pages = None
        _assert_readable_text(text)

    text = normalize_text(text)
    if not text.strip():
        raise APIError(
            422,
            "no_extractable_text",
            "No readable text was found in the uploaded file.",
            hints=["Upload a resume that contains selectable text."],
        )

    if len(text) > settings.max_text_chars:
        text = text[: settings.max_text_chars].rsplit("\n", 1)[0]
        warnings.append(
            f"Text was truncated to the first {settings.max_text_chars:,} characters."
        )

    return ExtractedDocument(
        filename=filename,
        text=text,
        format=fmt,
        pages=pages,
        size_bytes=len(data),
        warnings=warnings,
    )
