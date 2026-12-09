"""PDF validation and per-page text extraction (PyMuPDF), with optional OCR for scanned pages."""
from __future__ import annotations

from dataclasses import dataclass

import pymupdf

from app.core.logging import get_logger

log = get_logger(__name__)
MIN_TEXT_CHARS = 40


class InvalidDocument(ValueError):
    pass


@dataclass
class PageText:
    page_number: int  # 1-based
    text: str
    method: str  # text | ocr | ocr_required


def validate_pdf(data: bytes, max_bytes: int, max_pages: int) -> int:
    if len(data) == 0:
        raise InvalidDocument("Empty file.")
    if len(data) > max_bytes:
        raise InvalidDocument(f"File exceeds the {max_bytes // (1024 * 1024)} MB upload limit.")
    if not data[:1024].lstrip().startswith(b"%PDF-"):
        raise InvalidDocument("Not a PDF file (missing %PDF header).")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:
        raise InvalidDocument(f"PDF could not be parsed: {e}") from e
    try:
        if doc.needs_pass and not doc.authenticate(""):
            raise InvalidDocument("Password-protected PDFs are not supported.")
        if doc.page_count == 0:
            raise InvalidDocument("PDF has no pages.")
        if doc.page_count > max_pages:
            raise InvalidDocument(f"PDF has {doc.page_count} pages; limit is {max_pages}.")
        return doc.page_count
    finally:
        doc.close()


_ocr_engine = None


def ocr_available() -> bool:
    try:
        import paddleocr  # noqa: F401
        return True
    except Exception:
        return False


def _ocr_page(page) -> str:
    global _ocr_engine
    import numpy as np
    from paddleocr import PaddleOCR  # optional extra: `uv sync --extra ocr`

    if _ocr_engine is None:
        _ocr_engine = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
    pix = page.get_pixmap(dpi=200)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 4:
        img = img[:, :, :3]
    result = _ocr_engine.ocr(img, cls=True) or []
    lines = []
    for block in result:
        for item in block or []:
            lines.append(item[1][0])
    return "\n".join(lines)


def extract_pages(data: bytes) -> list[PageText]:
    out: list[PageText] = []
    use_ocr = None
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for i, page in enumerate(doc):
            text = page.get_text("text") or ""
            if len(text.strip()) >= MIN_TEXT_CHARS:
                out.append(PageText(i + 1, text, "text"))
                continue
            has_images = bool(page.get_images(full=False))
            if not has_images:
                out.append(PageText(i + 1, text, "text"))
                continue
            if use_ocr is None:
                use_ocr = ocr_available()
            if use_ocr:
                try:
                    out.append(PageText(i + 1, _ocr_page(page), "ocr"))
                    continue
                except Exception as e:
                    log.warning("OCR failed on page %d: %s", i + 1, e)
            out.append(PageText(i + 1, text, "ocr_required"))
    return out
