"""Builds the formatted .xlsx workbook from collected extraction records."""

from __future__ import annotations

from pathlib import Path
from typing import List, Sequence

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from utils import ExtractionRecord, RawTextRecord, get_logger

logger = get_logger(__name__)

STRUCTURED_HEADERS = [
    "Page",
    "Serial Number",
    "ID / EPIC Number",
    "Name",
    "Relation Name",
    "House Number",
    "Age",
    "Gender",
    "Additional Details",
]

RAW_HEADERS = ["Page", "Extracted Text"]

HEADER_FILL_COLOR = "1F4E78"
HEADER_FONT_COLOR = "FFFFFF"
MAX_COLUMN_WIDTH = 80
MIN_COLUMN_WIDTH = 10


class ExcelExporter:
    """Builds a workbook with a "Structured Data" sheet and/or a "Raw OCR Data"
    sheet, so a mixed batch of recognized and unrecognized documents doesn't
    lose anything."""

    def __init__(self) -> None:
        self._workbook = Workbook()
        self._workbook.remove(self._workbook.active)  # drop the default blank sheet
        self._structured_sheet: Worksheet | None = None
        self._raw_sheet: Worksheet | None = None

    def add_structured_records(self, records: Sequence[ExtractionRecord]) -> None:
        if not records:
            return

        if self._structured_sheet is None:
            self._structured_sheet = self._workbook.create_sheet("Structured Data")
            self._write_header(self._structured_sheet, STRUCTURED_HEADERS)

        for record in records:
            row = [
                record.page,
                self._sanitize(record.serial_number),
                self._sanitize(record.id_number),
                self._sanitize(record.name),
                self._sanitize(record.relation_name),
                self._sanitize(record.house_number),
                self._sanitize(record.age),
                self._sanitize(record.gender),
                self._sanitize(self._format_extra(record.extra)),
            ]
            self._structured_sheet.append(row)

    @staticmethod
    def _format_extra(extra: dict) -> str:
        """Render a record's extra fields (invoice totals, DOB, etc.) as a
        readable string so template-specific data isn't lost."""
        if not extra:
            return ""
        parts = [f"{key.replace('_', ' ').title()}: {value}" for key, value in extra.items() if value]
        return "; ".join(parts)

    def add_raw_records(self, records: Sequence[RawTextRecord]) -> None:
        if not records:
            return

        if self._raw_sheet is None:
            self._raw_sheet = self._workbook.create_sheet("Raw OCR Data")
            self._write_header(self._raw_sheet, RAW_HEADERS)

        for record in records:
            self._raw_sheet.append([record.page, self._sanitize(record.extracted_text)])

    @staticmethod
    def _sanitize(value: str) -> str:
        """Strip characters Excel's XML format forbids. Without this, a
        single stray control character (common in noisy OCR output) would
        crash the export partway through, leaving an incomplete workbook."""
        if not isinstance(value, str):
            return value
        return ILLEGAL_CHARACTERS_RE.sub("", value)

    def save(self, output_path: str | Path) -> Path:
        output_path = Path(output_path)

        if self._structured_sheet is None and self._raw_sheet is None:
            self._structured_sheet = self._workbook.create_sheet("Structured Data")
            self._write_header(self._structured_sheet, STRUCTURED_HEADERS)

        for sheet in (self._structured_sheet, self._raw_sheet):
            if sheet is not None:
                self._finalize_sheet(sheet)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        self._workbook.save(str(output_path))
        logger.info("Workbook saved to %s", output_path)
        return output_path

    @staticmethod
    def _write_header(sheet: Worksheet, headers: List[str]) -> None:
        sheet.append(headers)
        header_font = Font(bold=True, color=HEADER_FONT_COLOR, size=11)
        header_fill = PatternFill(start_color=HEADER_FILL_COLOR, end_color=HEADER_FILL_COLOR, fill_type="solid")
        header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        for col_index in range(1, len(headers) + 1):
            cell = sheet.cell(row=1, column=col_index)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_alignment

        sheet.row_dimensions[1].height = 22

    @staticmethod
    def _finalize_sheet(sheet: Worksheet) -> None:
        if sheet.max_row < 1:
            return

        sheet.freeze_panes = "A2"

        last_col_letter = get_column_letter(sheet.max_column)
        sheet.auto_filter.ref = f"A1:{last_col_letter}{sheet.max_row}"

        for col_index in range(1, sheet.max_column + 1):
            col_letter = get_column_letter(col_index)
            max_length = 0
            for row_index in range(1, sheet.max_row + 1):
                value = sheet.cell(row=row_index, column=col_index).value
                if value is not None:
                    max_length = max(max_length, len(str(value)))
            width = min(max(max_length + 3, MIN_COLUMN_WIDTH), MAX_COLUMN_WIDTH)
            sheet.column_dimensions[col_letter].width = width

        for row in sheet.iter_rows(min_row=2, max_row=sheet.max_row):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)


def export_records(
    output_path: str | Path,
    structured_records: Sequence[ExtractionRecord] | None = None,
    raw_records: Sequence[RawTextRecord] | None = None,
) -> Path:
    """One-shot helper: build and save a workbook from already-collected records."""
    exporter = ExcelExporter()
    if structured_records:
        exporter.add_structured_records(structured_records)
    if raw_records:
        exporter.add_raw_records(raw_records)
    return exporter.save(output_path)
