"""Shared types, logging, and file helpers used across the app."""

from __future__ import annotations

import logging
import re
import sys
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import List, Optional

APP_NAME = "PDF/Image to Excel Extractor"

SUPPORTED_PDF_EXTENSIONS = {".pdf"}
SUPPORTED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tiff", ".tif", ".bmp"}
SUPPORTED_EXTENSIONS = SUPPORTED_PDF_EXTENSIONS | SUPPORTED_IMAGE_EXTENSIONS

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
ASSETS_DIR = BASE_DIR / "assets"
TEMP_DIR = BASE_DIR / "temp"

for _dir in (OUTPUT_DIR, ASSETS_DIR, TEMP_DIR):
    _dir.mkdir(parents=True, exist_ok=True)


def get_logger(name: str = APP_NAME) -> logging.Logger:
    """Get a logger that writes to both stdout and temp/extractor.log."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.DEBUG)
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    try:
        file_handler = logging.FileHandler(TEMP_DIR / "extractor.log", encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        pass  # temp dir not writable, console logging still works

    return logger


class DocumentType(str, Enum):
    """Extraction templates available in the GUI."""

    AUTO_DETECT = "Auto Detect"
    VOTER_LIST = "Voter List"
    AADHAAR = "Aadhaar Card"
    PAN = "PAN Card"
    PASSPORT = "Passport"
    DRIVING_LICENCE = "Driving Licence"
    INVOICE = "Invoice"
    RECEIPT = "Receipt"
    BANK_STATEMENT = "Bank Statement"
    CUSTOM_OCR = "Custom OCR"

    @classmethod
    def values(cls) -> List[str]:
        return [member.value for member in cls]


@dataclass
class PageResult:
    """Raw extraction result for one page of one file."""

    file_name: str
    page_number: int
    raw_text: str
    source: str = "text"  # "text" (native PDF layer) or "ocr"
    error: Optional[str] = None


@dataclass
class ExtractionRecord:
    """One structured row for the Excel output. All templates normalize into this shape."""

    file_name: str
    page: int
    serial_number: str = ""
    id_number: str = ""       # EPIC / Aadhaar / PAN / Passport / DL number
    name: str = ""
    relation_name: str = ""   # father/husband/wife/mother name
    house_number: str = ""
    age: str = ""
    gender: str = ""
    extra: dict = field(default_factory=dict)  # template-specific fields (invoice totals, etc.)


@dataclass
class RawTextRecord:
    """One row for Custom OCR / fallback raw-text output."""

    file_name: str
    page: int
    extracted_text: str


def is_supported_file(path: str | Path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_EXTENSIONS


def is_pdf(path: str | Path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_PDF_EXTENSIONS


def is_image(path: str | Path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS


def make_temp_path(suffix: str = ".png") -> Path:
    return TEMP_DIR / f"{uuid.uuid4().hex}{suffix}"


def cleanup_temp_files() -> None:
    for item in TEMP_DIR.glob("*"):
        try:
            if item.is_file():
                item.unlink()
        except OSError:
            continue


def safe_output_path(output_dir: str | Path, base_name: str = "extracted_data") -> Path:
    """Build a collision-free .xlsx path, appending _1, _2, ... if the base name is taken."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    candidate = output_dir / f"{base_name}.xlsx"
    counter = 1
    while candidate.exists():
        candidate = output_dir / f"{base_name}_{counter}.xlsx"
        counter += 1
    return candidate


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def clean_line(line: str) -> str:
    """Strip stray OCR noise characters (pipes, bullets, etc.) from line edges."""
    line = line.strip()
    line = re.sub(r"^[|_\-•·:;,.\s]+", "", line)
    line = re.sub(r"[|_\-•·:;,.\s]+$", "", line)
    return line.strip()


def extract_digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


# ASCII control chars sometimes get embedded invisibly in PDF text layers
# (e.g. NUL bytes used as font/ligature artifacts) or in noisy OCR output.
# They're invisible on screen but break regex parsing and are rejected by
# Excel's XML format, so we strip them right after extraction.
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def strip_control_characters(text: str) -> str:
    if not text:
        return text
    return _CONTROL_CHAR_RE.sub("", text)
