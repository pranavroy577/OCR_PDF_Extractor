"""Orchestrates the full pipeline for a batch of files:
pdf/image processing -> OCR -> parsing -> excel export.

No GUI code here, so this can run headless and be reused unchanged by gui.py.
Progress/log/preview are reported via callbacks rather than direct widget
calls, and a cancel_event allows cooperative cancellation between pages.
"""

from __future__ import annotations

import threading
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Union

from excel_export import ExcelExporter
from image_processor import ImageProcessor
from ocr_engine import OCREngine, OCREngineError
from parser import ParserFactory
from pdf_processor import PDFOpenError, PDFProcessor
from utils import (
    DocumentType,
    ExtractionRecord,
    RawTextRecord,
    get_logger,
    is_image,
    is_pdf,
    is_supported_file,
    safe_output_path,
    strip_control_characters,
)

logger = get_logger(__name__)

ProgressCallback = Callable[[int, int, str], None]
LogCallback = Callable[[str, str], None]
PreviewCallback = Callable[[List[Union[ExtractionRecord, RawTextRecord]]], None]


@dataclass
class BatchResult:
    output_path: Optional[Path] = None
    files_processed: int = 0
    files_failed: int = 0
    pages_processed: int = 0
    total_records: int = 0
    errors: List[str] = field(default_factory=list)
    cancelled: bool = False


class ExtractionEngine:
    def __init__(
        self,
        template: DocumentType = DocumentType.AUTO_DETECT,
        ocr_languages: Optional[List[str]] = None,
        use_gpu: bool = False,
    ) -> None:
        self.template = template
        self.pdf_processor = PDFProcessor()
        self.image_processor = ImageProcessor()
        self.ocr_engine = OCREngine(languages=ocr_languages, use_gpu=use_gpu)
        self.parser_factory = ParserFactory()

    def process_batch(
        self,
        file_paths: List[str],
        output_dir: str,
        output_base_name: str = "extracted_data",
        cancel_event: Optional[threading.Event] = None,
        on_progress: Optional[ProgressCallback] = None,
        on_log: Optional[LogCallback] = None,
        on_preview: Optional[PreviewCallback] = None,
    ) -> BatchResult:
        cancel_event = cancel_event or threading.Event()
        result = BatchResult()
        exporter = ExcelExporter()
        total_files = len(file_paths)

        def log(level: str, message: str) -> None:
            getattr(logger, level if level in ("info", "warning", "error", "debug") else "info")(message)
            if on_log:
                on_log(level, message)

        def progress(current: int, total: int, message: str) -> None:
            if on_progress:
                on_progress(current, total, message)

        log("info", f"Starting batch: {total_files} file(s) selected.")

        for file_index, file_path in enumerate(file_paths, start=1):
            if cancel_event.is_set():
                result.cancelled = True
                log("warning", "Processing cancelled by user.")
                break

            file_name = Path(file_path).name
            progress(file_index - 1, total_files, f"Processing {file_name} ({file_index}/{total_files})")

            if not is_supported_file(file_path):
                msg = f"Skipped unsupported file: {file_name}"
                log("warning", msg)
                result.errors.append(msg)
                result.files_failed += 1
                continue

            try:
                if is_pdf(file_path):
                    page_count = self._process_pdf(file_path, exporter, cancel_event, log, on_preview)
                elif is_image(file_path):
                    page_count = self._process_image(file_path, exporter, log, on_preview)
                else:
                    page_count = 0

                result.pages_processed += page_count
                result.files_processed += 1
                log("info", f"Finished {file_name}: {page_count} page(s) processed.")

            except PDFOpenError as exc:
                msg = f"Could not process '{file_name}': {exc}"
                log("error", msg)
                result.errors.append(msg)
                result.files_failed += 1
                continue
            except Exception as exc:  # noqa: BLE001 - keep the batch alive on any per-file failure
                msg = f"Unexpected error processing '{file_name}': {exc}"
                log("error", msg)
                logger.debug(traceback.format_exc())
                result.errors.append(msg)
                result.files_failed += 1
                continue

            progress(file_index, total_files, f"Completed {file_name}")

        if cancel_event.is_set():
            result.cancelled = True

        output_path = safe_output_path(output_dir, output_base_name)
        exporter.save(output_path)
        result.output_path = output_path
        result.total_records = self._count_records(exporter)

        log("info", f"Batch finished. Workbook saved to: {output_path}")
        return result

    def _process_pdf(
        self,
        file_path: str,
        exporter: ExcelExporter,
        cancel_event: threading.Event,
        log: Callable[[str, str], None],
        on_preview: Optional[PreviewCallback],
    ) -> int:
        file_name = Path(file_path).name
        page_count = 0

        for page_number, page, needs_ocr in self.pdf_processor.iter_pages(file_path):
            if cancel_event.is_set():
                break

            try:
                if needs_ocr:
                    raw_text = self._ocr_pdf_page(page, log, file_name, page_number)
                else:
                    raw_text = self.pdf_processor.extract_native_text(page)
            except Exception as exc:  # noqa: BLE001
                log("error", f"Failed to extract page {page_number} of '{file_name}': {exc}")
                continue

            raw_text = strip_control_characters(raw_text)

            if not raw_text or not raw_text.strip():
                log("warning", f"Page {page_number} of '{file_name}' appears empty — skipped.")
                page_count += 1
                continue

            self._parse_and_store(file_name, page_number, raw_text, exporter, on_preview)
            page_count += 1

        return page_count

    def _process_image(
        self,
        file_path: str,
        exporter: ExcelExporter,
        log: Callable[[str, str], None],
        on_preview: Optional[PreviewCallback],
    ) -> int:
        file_name = Path(file_path).name
        try:
            raw_image = self.image_processor.load_image(file_path)
        except ValueError as exc:
            log("error", str(exc))
            return 0

        try:
            processed = self.image_processor.preprocess(raw_image)
            raw_text = self.ocr_engine.extract_text(processed, detail=True)
            raw_text = strip_control_characters(raw_text)
        except OCREngineError as exc:
            log("error", f"OCR failed for '{file_name}': {exc}")
            return 0

        if not raw_text or not raw_text.strip():
            log("warning", f"No text found in '{file_name}'.")
            return 1

        self._parse_and_store(file_name, 1, raw_text, exporter, on_preview)
        return 1

    def _ocr_pdf_page(self, page, log: Callable[[str, str], None], file_name: str, page_number: int) -> str:
        rendered = self.pdf_processor.render_page_to_image(page)
        processed = self.image_processor.preprocess(rendered)
        try:
            return self.ocr_engine.extract_text(processed, detail=True)
        except OCREngineError as exc:
            log("error", f"OCR failed on page {page_number} of '{file_name}': {exc}")
            return ""

    def _parse_and_store(
        self,
        file_name: str,
        page_number: int,
        raw_text: str,
        exporter: ExcelExporter,
        on_preview: Optional[PreviewCallback],
    ) -> None:
        resolved_type, records = self.parser_factory.parse_page(self.template, file_name, page_number, raw_text)

        if resolved_type == DocumentType.CUSTOM_OCR:
            exporter.add_raw_records(records)  # type: ignore[arg-type]
        else:
            exporter.add_structured_records(records)  # type: ignore[arg-type]

        if on_preview and records:
            on_preview(records)

    @staticmethod
    def _count_records(exporter: ExcelExporter) -> int:
        total = 0
        for sheet in (exporter._structured_sheet, exporter._raw_sheet):  # noqa: SLF001
            if sheet is not None and sheet.max_row > 1:
                total += sheet.max_row - 1
        return total
