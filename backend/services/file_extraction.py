"""Extract plain text from uploaded files: PDF, DOCX, TXT, MD and images (OCR).

Files are processed in memory and never written to disk. Content is checked
against the extension, not just trusted from the file name.
"""
import io
import logging
import zipfile
from dataclasses import dataclass
from pathlib import Path

import docx
import pymupdf
from docx.table import Table
from docx.text.paragraph import Paragraph

from ..errors import ApiError
from . import ocr_service

logger = logging.getLogger(__name__)

MAX_PDF_PAGES = 50
MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024

# extension -> source_type stored in event_notes
SUPPORTED = {
    ".txt": "typed",
    ".md": "typed",
    ".pdf": "pdf",
    ".docx": "docx",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
}

_IMAGE_MAGIC = {
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
}


@dataclass
class ExtractedText:
    text: str
    source_type: str
    filename: str


def _clean_filename(filename: str) -> str:
    name = Path(filename.replace("\\", "/")).name
    name = "".join(ch for ch in name if ch.isprintable())
    return name[:200] or "upload"


def extract_text(filename: str, data: bytes) -> ExtractedText:
    name = _clean_filename(filename)
    ext = Path(name).suffix.lower()
    if ext not in SUPPORTED:
        raise ApiError(
            f"{name}: unsupported file type '{ext or 'none'}'. "
            f"Supported: {', '.join(sorted(SUPPORTED))}.",
            415,
        )
    if not data:
        raise ApiError(f"{name}: file is empty.")

    source_type = SUPPORTED[ext]
    if source_type == "pdf":
        text = _read_pdf(name, data)
    elif source_type == "docx":
        text = _read_docx(name, data)
    elif source_type == "image":
        text = _read_image(name, data, ext)
    else:
        text = _read_text(name, data)
    return ExtractedText(text=text, source_type=source_type, filename=name)


def _read_text(name: str, data: bytes) -> str:
    if b"\x00" in data:
        raise ApiError(f"{name}: does not look like a text file.", 422)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ApiError(f"{name}: text files must be UTF-8 encoded.", 422)
    if not text.strip():
        raise ApiError(f"{name}: no text found.", 422)
    return text


def _read_image(name: str, data: bytes, ext: str) -> str:
    if not data.startswith(_IMAGE_MAGIC[ext]):
        raise ApiError(f"{name}: file content is not a valid {ext.lstrip('.').upper()} image.", 422)
    try:
        text = ocr_service.read_image_text(data)
    except ocr_service.OcrUnavailableError as exc:
        raise ApiError(f"{name}: {exc}", 503)
    except ocr_service.ImageTooLargeError as exc:
        raise ApiError(f"{name}: {exc}", 422)
    except Exception:
        logger.exception("OCR failed for %s", name)
        raise ApiError(f"{name}: could not read text from this image.", 422)
    if not text.strip():
        raise ApiError(f"{name}: no text detected in the image.", 422)
    return text


def _read_pdf(name: str, data: bytes) -> str:
    if not data.startswith(b"%PDF-"):
        raise ApiError(f"{name}: file content is not a PDF.", 422)
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise ApiError(f"{name}: PDF is password-protected.", 422)
            if doc.page_count > MAX_PDF_PAGES:
                raise ApiError(
                    f"{name}: PDF has {doc.page_count} pages; the limit is {MAX_PDF_PAGES}.", 422
                )
            pages = [page.get_text("text") for page in doc]
    except ApiError:
        raise
    except Exception:
        logger.exception("PDF extraction failed for %s", name)
        raise ApiError(f"{name}: could not read this PDF.", 422)

    text = "\n\n".join(p.strip() for p in pages if p.strip())
    if not text:
        raise ApiError(
            f"{name}: no extractable text. This looks like a scanned PDF; "
            "scanned documents are not supported yet.",
            422,
        )
    return text


def _docx_lines(document) -> list[str]:
    """Paragraphs and table rows, in document order."""
    lines = []
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            lines.append(Paragraph(child, document).text)
        elif tag == "tbl":
            for row in Table(child, document).rows:
                cells = []
                for cell in row.cells:
                    value = cell.text.strip()
                    # merged cells repeat their text; skip consecutive duplicates
                    if value and (not cells or cells[-1] != value):
                        cells.append(value)
                if cells:
                    lines.append(" | ".join(cells))
    return lines


def _read_docx(name: str, data: bytes) -> str:
    if not data.startswith(b"PK\x03\x04"):
        raise ApiError(f"{name}: file content is not a DOCX.", 422)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(info.file_size for info in archive.infolist()) > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise ApiError(f"{name}: DOCX is too large when unpacked.", 422)
        document = docx.Document(io.BytesIO(data))
        lines = _docx_lines(document)
    except ApiError:
        raise
    except Exception:
        logger.exception("DOCX extraction failed for %s", name)
        raise ApiError(f"{name}: could not read this DOCX.", 422)

    text = "\n".join(lines)
    if not text.strip():
        raise ApiError(f"{name}: no text found.", 422)
    return text