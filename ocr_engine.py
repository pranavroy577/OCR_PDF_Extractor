"""Thin wrapper around EasyOCR for turning preprocessed images into text."""

from __future__ import annotations

from typing import List, Optional

import numpy as np

from utils import get_logger

logger = get_logger(__name__)


class OCREngineError(Exception):
    pass


class OCREngine:
    def __init__(self, languages: Optional[List[str]] = None, use_gpu: bool = False) -> None:
        self.languages = languages or ["en"]
        self.use_gpu = use_gpu
        self._reader = None  # lazy-loaded, EasyOCR model weights are expensive to load

    def _get_reader(self):
        if self._reader is None:
            logger.info("Initializing EasyOCR reader (languages=%s, gpu=%s)...", self.languages, self.use_gpu)
            import easyocr

            self._reader = easyocr.Reader(self.languages, gpu=self.use_gpu, verbose=False)
            logger.info("EasyOCR reader ready.")
        return self._reader

    def extract_text(self, image: np.ndarray, detail: bool = False) -> str:
        """Run OCR and return extracted lines joined by newlines.

        detail=True sorts results into reading order first (slower, but keeps
        table/form layout sane for the structured parsers).
        """
        try:
            reader = self._get_reader()
            results = reader.readtext(image, detail=1, paragraph=False)
        except Exception as exc:  # noqa: BLE001
            raise OCREngineError(f"OCR failed: {exc}") from exc

        if not results:
            return ""

        if detail:
            results = self._sort_reading_order(results)

        lines = [text.strip() for (_bbox, text, _conf) in results if text and text.strip()]
        return "\n".join(lines)

    def extract_lines_with_boxes(self, image: np.ndarray):
        """Return raw (bbox, text, confidence) tuples in reading order."""
        try:
            reader = self._get_reader()
            results = reader.readtext(image, detail=1, paragraph=False)
        except Exception as exc:  # noqa: BLE001
            raise OCREngineError(f"OCR failed: {exc}") from exc

        return self._sort_reading_order(results)

    @staticmethod
    def _sort_reading_order(results):
        """Group detections into rows by vertical position, then sort each row left-to-right."""
        if not results:
            return results

        def vertical_center(item):
            ys = [pt[1] for pt in item[0]]
            return sum(ys) / len(ys)

        def horizontal_left(item):
            xs = [pt[0] for pt in item[0]]
            return min(xs)

        results_sorted = sorted(results, key=vertical_center)
        row_height_tolerance = 15  # px

        rows: List[list] = []
        for item in results_sorted:
            placed = False
            for row in rows:
                if abs(vertical_center(row[0]) - vertical_center(item)) <= row_height_tolerance:
                    row.append(item)
                    placed = True
                    break
            if not placed:
                rows.append([item])

        ordered: List = []
        for row in rows:
            ordered.extend(sorted(row, key=horizontal_left))
        return ordered
