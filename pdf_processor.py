"""PDF handling: safe opening, digital-vs-scanned detection, native text
extraction, and page rasterization for OCR."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, Optional

import fitz  # PyMuPDF
import numpy as np

from utils import get_logger

logger = get_logger(__name__)


class PDFOpenError(Exception):
    pass


class PDFProcessor:
    MIN_TEXT_LENGTH_FOR_DIGITAL = 5  # below this, treat the page as scanned and route to OCR
    RENDER_DPI = 300  # good accuracy/speed tradeoff for EasyOCR

    def __init__(self, password: Optional[str] = None) -> None:
        self.password = password

    def open_document(self, path: str | Path) -> fitz.Document:
        path = str(path)
        try:
            doc = fitz.open(path)
        except Exception as exc:  # noqa: BLE001
            raise PDFOpenError(f"Could not open PDF (possibly corrupted): {exc}") from exc

        if doc.is_encrypted:
            candidates = [self.password] if self.password else []
            candidates.append("")  # try blank password as a last resort
            authenticated = False
            for candidate in candidates:
                if candidate is None:
                    continue
                try:
                    if doc.authenticate(candidate):
                        authenticated = True
                        break
                except Exception:  # noqa: BLE001
                    continue
            if not authenticated:
                doc.close()
                raise PDFOpenError(
                    "PDF is password-protected and could not be unlocked with the provided password."
                )

        if doc.page_count == 0:
            doc.close()
            raise PDFOpenError("PDF contains no pages.")

        return doc

    def page_has_text_layer(self, page: fitz.Page) -> bool:
        text = page.get_text("text") or ""
        return len(text.strip()) >= self.MIN_TEXT_LENGTH_FOR_DIGITAL

    def extract_native_text(self, page: fitz.Page) -> str:
        return (page.get_text("text") or "").strip()

    def render_page_to_image(self, page: fitz.Page) -> np.ndarray:
        zoom = self.RENDER_DPI / 72  # PDF default is 72 DPI
        matrix = fitz.Matrix(zoom, zoom)
        pixmap = page.get_pixmap(matrix=matrix, colorspace=fitz.csRGB, alpha=False)

        img = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
            pixmap.height, pixmap.width, pixmap.n
        )
        return img[:, :, ::-1].copy()  # RGB -> BGR

    def iter_pages(self, path: str | Path) -> Iterator[tuple]:
        """Stream (page_index, page, needs_ocr) tuples without loading the whole doc into memory."""
        doc = self.open_document(path)
        try:
            for page_index in range(doc.page_count):
                page = doc.load_page(page_index)
                needs_ocr = not self.page_has_text_layer(page)
                yield (page_index + 1, page, needs_ocr)
        finally:
            doc.close()

    def get_page_count(self, path: str | Path) -> int:
        doc = self.open_document(path)
        try:
            return doc.page_count
        finally:
            doc.close()
