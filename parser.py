"""Template-specific parsers that turn raw extracted text into structured
ExtractionRecord rows, plus auto-detection of document type."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import List

from utils import DocumentType, ExtractionRecord, RawTextRecord, clean_line, extract_digits, get_logger

logger = get_logger(__name__)


class BaseParser(ABC):
    document_type: DocumentType

    @abstractmethod
    def parse(self, file_name: str, page: int, raw_text: str) -> List[ExtractionRecord]:
        raise NotImplementedError


class VoterListParser(BaseParser):
    """Parses Indian electoral-roll style PDFs. Supports both English and
    Hindi field labels since real-world exports use either."""

    document_type = DocumentType.VOTER_LIST

    _SERIAL_RE = re.compile(r"(?:Serial\s*No\.?|S\.?\s*No\.?|Sl\.?\s*No\.?|क्रमांक|भाग\s*सं)\s*[:\-]?\s*(\d+)", re.IGNORECASE)
    _EPIC_RE = re.compile(r"\b([A-Z]{3}\d{7}|\d{6,10})\b")
    _NAME_RE = re.compile(r"(?:^|\n)\s*(?:Name|नाम)\s*[:\-]\s*([A-Za-z\u0900-\u097F .]+)", re.IGNORECASE)
    _RELATION_RE = re.compile(
        r"(?:Father'?s?\s*Name|Husband'?s?\s*Name|Mother'?s?\s*Name|Relation'?s?\s*Name|"
        r"पिता\s*/?\s*पति|पिता\s*का\s*नाम|पति\s*का\s*नाम|माता\s*का\s*नाम)\s*[:\-]\s*([A-Za-z\u0900-\u097F .]+)",
        re.IGNORECASE,
    )
    _HOUSE_RE = re.compile(r"(?:House\s*(?:No\.?|Number)|मकान(?:\s*सं\.?)?)\s*[:\-]?\s*([A-Za-z0-9\-/]+)", re.IGNORECASE)
    _AGE_RE = re.compile(r"(?:Age|उम्र)\s*[:\-]?\s*(\d{1,3})", re.IGNORECASE)
    _GENDER_RE = re.compile(
        r"(?:Gender|लिंग)\s*[:\-]?\s*(Male|Female|M|F|Other|Third\s*Gender|पुरुष|स्त्री|महिला|अन्य)",
        re.IGNORECASE,
    )

    # Some Hindi-language exports mark each voter block with a compact
    # "<serial>  /<id>" line (e.g. "3  /2106257") instead of a labeled
    # "Serial No:" line. This is a fallback for that shorthand.
    _SERIAL_EPIC_SHORTHAND_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$", re.MULTILINE)

    _BLOCK_SPLIT_RE = re.compile(
        r"(?=(?:Serial\s*No\.?|S\.?\s*No\.?|Sl\.?\s*No\.?)\s*[:\-]?\s*\d+|^\s*\d+\s*/\s*\d+\s*$)",
        re.IGNORECASE | re.MULTILINE,
    )

    def parse(self, file_name: str, page: int, raw_text: str) -> List[ExtractionRecord]:
        records: List[ExtractionRecord] = []
        if not raw_text or not raw_text.strip():
            return records

        blocks = [b for b in self._BLOCK_SPLIT_RE.split(raw_text) if b.strip()]
        if len(blocks) <= 1:
            blocks = [raw_text]

        for block in blocks:
            serial_match = self._SERIAL_RE.search(block)
            epic_match = self._EPIC_RE.search(block)
            name_match = self._NAME_RE.search(block)
            relation_match = self._RELATION_RE.search(block)
            house_match = self._HOUSE_RE.search(block)
            age_match = self._AGE_RE.search(block)
            gender_match = self._GENDER_RE.search(block)

            shorthand_match = self._SERIAL_EPIC_SHORTHAND_RE.search(block)
            serial_value = clean_line(serial_match.group(1)) if serial_match else ""
            epic_value = clean_line(epic_match.group(1)) if epic_match else ""
            if shorthand_match:
                if not serial_value:
                    serial_value = clean_line(shorthand_match.group(1))
                if not epic_value:
                    epic_value = clean_line(shorthand_match.group(2))

            if not any([serial_value, epic_value, name_match]):
                continue  # likely header/noise, not an actual voter block

            records.append(ExtractionRecord(
                file_name=file_name,
                page=page,
                serial_number=serial_value,
                id_number=epic_value,
                name=clean_line(name_match.group(1)) if name_match else "",
                relation_name=clean_line(relation_match.group(1)) if relation_match else "",
                house_number=clean_line(house_match.group(1)) if house_match else "",
                age=extract_digits(age_match.group(1)) if age_match else "",
                gender=clean_line(gender_match.group(1)) if gender_match else "",
            ))

        return records


class AadhaarParser(BaseParser):
    document_type = DocumentType.AADHAAR

    _UID_RE = re.compile(r"\b(\d{4}\s?\d{4}\s?\d{4})\b")
    _DOB_RE = re.compile(r"(?:DOB|Date\s*of\s*Birth)\s*[:\-]?\s*(\d{2}[/\-]\d{2}[/\-]\d{4})", re.IGNORECASE)
    _GENDER_RE = re.compile(r"\b(Male|Female|Transgender)\b", re.IGNORECASE)

    _HEADER_BOILERPLATE = (
        "government", "india", "unique identification", "authority",
        "aadhaar", "uidai", "gender", "male", "female",
    )

    def parse(self, file_name: str, page: int, raw_text: str) -> List[ExtractionRecord]:
        if not raw_text or not raw_text.strip():
            return []

        uid_match = self._UID_RE.search(raw_text)
        dob_match = self._DOB_RE.search(raw_text)
        gender_match = self._GENDER_RE.search(raw_text)
        name = self._guess_name(raw_text)

        if not any([uid_match, name, dob_match]):
            return []

        return [ExtractionRecord(
            file_name=file_name,
            page=page,
            id_number=clean_line(uid_match.group(1)) if uid_match else "",
            name=name,
            gender=clean_line(gender_match.group(1)) if gender_match else "",
            extra={"dob": clean_line(dob_match.group(1)) if dob_match else ""},
        )]

    @classmethod
    def _guess_name(cls, text: str) -> str:
        """First all-letters line that isn't standard header boilerplate."""
        for line in text.splitlines():
            line = clean_line(line)
            if not (len(line) >= 3 and re.fullmatch(r"[A-Za-z .]+", line)):
                continue
            if any(term in line.lower() for term in cls._HEADER_BOILERPLATE):
                continue
            return line
        return ""


class PANParser(BaseParser):
    document_type = DocumentType.PAN

    _PAN_RE = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")
    _DOB_RE = re.compile(r"(\d{2}[/\-]\d{2}[/\-]\d{4})")

    def parse(self, file_name: str, page: int, raw_text: str) -> List[ExtractionRecord]:
        if not raw_text or not raw_text.strip():
            return []

        pan_match = self._PAN_RE.search(raw_text)
        dob_match = self._DOB_RE.search(raw_text)
        lines = [clean_line(ln) for ln in raw_text.splitlines() if clean_line(ln)]
        name, father_name = self._guess_names(lines)

        if not any([pan_match, name]):
            return []

        return [ExtractionRecord(
            file_name=file_name,
            page=page,
            id_number=clean_line(pan_match.group(1)) if pan_match else "",
            name=name,
            relation_name=father_name,
            extra={"dob": clean_line(dob_match.group(1)) if dob_match else ""},
        )]

    @staticmethod
    def _guess_names(lines: List[str]) -> tuple:
        """Name and father's name are typically the first two all-letters
        lines that aren't part of the card's standard header text."""
        candidates = [
            ln for ln in lines if re.fullmatch(r"[A-Za-z .]+", ln)
            and "income tax" not in ln.lower() and "govt" not in ln.lower()
            and "india" not in ln.lower() and "permanent account" not in ln.lower()
        ]
        name = candidates[0] if len(candidates) > 0 else ""
        father_name = candidates[1] if len(candidates) > 1 else ""
        return name, father_name


class PassportParser(BaseParser):
    document_type = DocumentType.PASSPORT

    _PASSPORT_NO_RE = re.compile(r"\b([A-Z]\d{7})\b")
    _NAME_RE = re.compile(r"(?:Surname|Given\s*Name[s]?)\s*[:\-]?\s*([A-Za-z .]+)", re.IGNORECASE)
    _DOB_RE = re.compile(r"(?:Date\s*of\s*Birth|DOB)\s*[:\-]?\s*(\d{2}[/\-]\d{2}[/\-]\d{4})", re.IGNORECASE)
    _GENDER_RE = re.compile(r"\b(Male|Female|M|F)\b(?=\s*(?:\n|$|Nationality))", re.IGNORECASE)

    def parse(self, file_name: str, page: int, raw_text: str) -> List[ExtractionRecord]:
        if not raw_text or not raw_text.strip():
            return []

        passport_no = self._PASSPORT_NO_RE.search(raw_text)
        name_match = self._NAME_RE.search(raw_text)
        dob_match = self._DOB_RE.search(raw_text)
        gender_match = self._GENDER_RE.search(raw_text)

        if not any([passport_no, name_match]):
            return []

        return [ExtractionRecord(
            file_name=file_name,
            page=page,
            id_number=clean_line(passport_no.group(1)) if passport_no else "",
            name=clean_line(name_match.group(1)) if name_match else "",
            gender=clean_line(gender_match.group(1)) if gender_match else "",
            extra={"dob": clean_line(dob_match.group(1)) if dob_match else ""},
        )]


class DrivingLicenceParser(BaseParser):
    document_type = DocumentType.DRIVING_LICENCE

    _DL_NO_RE = re.compile(r"\b([A-Z]{2}\d{2}\s?\d{4,11})\b")
    _NAME_RE = re.compile(r"Name\s*[:\-]?\s*([A-Za-z .]+)", re.IGNORECASE)
    _DOB_RE = re.compile(r"(?:DOB|Date\s*of\s*Birth)\s*[:\-]?\s*(\d{2}[/\-]\d{2}[/\-]\d{4})", re.IGNORECASE)
    _SON_DAUGHTER_RE = re.compile(
        r"(?:S/O|D/O|W/O|Son\s*of|Daughter\s*of|Wife\s*of)\s*[:\-]?\s*([A-Za-z .]+)", re.IGNORECASE
    )

    def parse(self, file_name: str, page: int, raw_text: str) -> List[ExtractionRecord]:
        if not raw_text or not raw_text.strip():
            return []

        dl_match = self._DL_NO_RE.search(raw_text)
        name_match = self._NAME_RE.search(raw_text)
        dob_match = self._DOB_RE.search(raw_text)
        relation_match = self._SON_DAUGHTER_RE.search(raw_text)

        if not any([dl_match, name_match]):
            return []

        return [ExtractionRecord(
            file_name=file_name,
            page=page,
            id_number=clean_line(dl_match.group(1)) if dl_match else "",
            name=clean_line(name_match.group(1)) if name_match else "",
            relation_name=clean_line(relation_match.group(1)) if relation_match else "",
            extra={"dob": clean_line(dob_match.group(1)) if dob_match else ""},
        )]


class InvoiceParser(BaseParser):
    document_type = DocumentType.INVOICE

    _INVOICE_NO_RE = re.compile(r"(?:Invoice\s*(?:No\.?|Number)|Inv\s*No\.?)\s*[:\-]?\s*([A-Za-z0-9\-/]+)", re.IGNORECASE)
    _DATE_RE = re.compile(r"(?:Invoice\s*Date|Date)\s*[:\-]?\s*(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4})", re.IGNORECASE)
    _TOTAL_RE = re.compile(
        r"(?:Grand\s*Total|Total\s*Amount|Total)\s*[:\-]?\s*(?:Rs\.?|INR|\$|₹)?\s*([\d,]+\.?\d*)", re.IGNORECASE
    )

    def parse(self, file_name: str, page: int, raw_text: str) -> List[ExtractionRecord]:
        if not raw_text or not raw_text.strip():
            return []

        invoice_match = self._INVOICE_NO_RE.search(raw_text)
        date_match = self._DATE_RE.search(raw_text)
        total_match = self._TOTAL_RE.search(raw_text)

        if not any([invoice_match, total_match]):
            return []

        return [ExtractionRecord(
            file_name=file_name,
            page=page,
            id_number=clean_line(invoice_match.group(1)) if invoice_match else "",
            extra={
                "invoice_date": clean_line(date_match.group(1)) if date_match else "",
                "total_amount": clean_line(total_match.group(1)) if total_match else "",
            },
        )]


class ReceiptParser(BaseParser):
    document_type = DocumentType.RECEIPT

    _RECEIPT_NO_RE = re.compile(r"(?:Receipt\s*(?:No\.?|Number)|Bill\s*No\.?)\s*[:\-]?\s*([A-Za-z0-9\-/]+)", re.IGNORECASE)
    _DATE_RE = re.compile(r"Date\s*[:\-]?\s*(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4})", re.IGNORECASE)
    _TOTAL_RE = re.compile(r"(?:Total|Amount\s*Paid|Grand\s*Total)\s*[:\-]?\s*(?:Rs\.?|INR|\$|₹)?\s*([\d,]+\.?\d*)", re.IGNORECASE)

    def parse(self, file_name: str, page: int, raw_text: str) -> List[ExtractionRecord]:
        if not raw_text or not raw_text.strip():
            return []

        receipt_match = self._RECEIPT_NO_RE.search(raw_text)
        date_match = self._DATE_RE.search(raw_text)
        total_match = self._TOTAL_RE.search(raw_text)

        if not any([receipt_match, total_match]):
            return []

        return [ExtractionRecord(
            file_name=file_name,
            page=page,
            id_number=clean_line(receipt_match.group(1)) if receipt_match else "",
            extra={
                "receipt_date": clean_line(date_match.group(1)) if date_match else "",
                "total_amount": clean_line(total_match.group(1)) if total_match else "",
            },
        )]


class BankStatementParser(BaseParser):
    """Each matched transaction line becomes one record. Expected format:
    DD/MM/YYYY  Description...  Debit  Credit  Balance"""

    document_type = DocumentType.BANK_STATEMENT

    _TXN_LINE_RE = re.compile(
        r"(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4})\s+(.+?)\s+([\d,]+\.\d{2})?\s+([\d,]+\.\d{2})?\s+([\d,]+\.\d{2})\s*$"
    )

    def parse(self, file_name: str, page: int, raw_text: str) -> List[ExtractionRecord]:
        records: List[ExtractionRecord] = []
        if not raw_text or not raw_text.strip():
            return records

        for line in raw_text.splitlines():
            match = self._TXN_LINE_RE.match(clean_line(line))
            if not match:
                continue
            date, description, debit, credit, balance = match.groups()
            records.append(ExtractionRecord(
                file_name=file_name,
                page=page,
                extra={
                    "date": date,
                    "description": clean_line(description),
                    "debit": debit or "",
                    "credit": credit or "",
                    "balance": balance or "",
                },
            ))

        return records


class CustomOCRParser:
    """Fallback for Custom OCR mode or unrecognized documents: one raw-text row per page."""

    document_type = DocumentType.CUSTOM_OCR

    def parse(self, file_name: str, page: int, raw_text: str) -> List[RawTextRecord]:
        return [RawTextRecord(file_name=file_name, page=page, extracted_text=(raw_text or "").strip())]


class AutoDetector:
    """Scores raw text against each template's keyword patterns and returns the best match."""

    _KEYWORD_SCORES = {
        DocumentType.VOTER_LIST: [
            r"electoral\s*roll", r"epic\s*no", r"part\s*no", r"polling\s*station",
            r"election\s*commission", r"elector'?s?\s*name",
            r"निर्वाचक\s*नामावली", r"मतदाता\s*सूची", r"भाग\s*सं", r"विधान\s*सभा",
            r"निर्वाचन\s*आयोग", r"नगर\s*निगम", r"पिता\s*/?\s*पति", r"मकान",
        ],
        DocumentType.AADHAAR: [
            r"unique\s*identification", r"aadhaar", r"uidai", r"government\s*of\s*india",
        ],
        DocumentType.PAN: [
            r"permanent\s*account\s*number", r"income\s*tax\s*department", r"\b[A-Z]{5}\d{4}[A-Z]\b",
        ],
        DocumentType.PASSPORT: [
            r"republic\s*of\s*india", r"passport\s*no", r"type\s*p", r"nationality", r"place\s*of\s*issue",
        ],
        DocumentType.DRIVING_LICENCE: [
            r"driving\s*licen[cs]e", r"transport\s*department", r"\bmcwg\b", r"\block\b.*\bnon-?transport\b",
        ],
        DocumentType.INVOICE: [
            r"invoice\s*no", r"invoice\s*date", r"bill\s*to", r"gstin", r"grand\s*total",
        ],
        DocumentType.RECEIPT: [
            r"receipt\s*no", r"cash\s*receipt", r"amount\s*paid", r"thank\s*you\s*for\s*your\s*purchase",
        ],
        DocumentType.BANK_STATEMENT: [
            r"account\s*statement", r"statement\s*of\s*account", r"opening\s*balance", r"closing\s*balance",
            r"ifsc", r"transaction\s*date",
        ],
    }

    def detect(self, text: str) -> DocumentType:
        if not text or not text.strip():
            return DocumentType.CUSTOM_OCR

        lowered = text.lower()
        best_type = DocumentType.CUSTOM_OCR
        best_score = 0

        for doc_type, patterns in self._KEYWORD_SCORES.items():
            score = sum(1 for pattern in patterns if re.search(pattern, lowered, re.IGNORECASE))
            if score > best_score:
                best_score = score
                best_type = doc_type

        return best_type if best_score > 0 else DocumentType.CUSTOM_OCR


class ParserFactory:
    def __init__(self) -> None:
        self._parsers = {
            DocumentType.VOTER_LIST: VoterListParser(),
            DocumentType.AADHAAR: AadhaarParser(),
            DocumentType.PAN: PANParser(),
            DocumentType.PASSPORT: PassportParser(),
            DocumentType.DRIVING_LICENCE: DrivingLicenceParser(),
            DocumentType.INVOICE: InvoiceParser(),
            DocumentType.RECEIPT: ReceiptParser(),
            DocumentType.BANK_STATEMENT: BankStatementParser(),
        }
        self._custom_parser = CustomOCRParser()
        self._auto_detector = AutoDetector()

    def get_parser(self, document_type: DocumentType):
        if document_type == DocumentType.CUSTOM_OCR:
            return self._custom_parser
        return self._parsers.get(document_type, self._custom_parser)

    def detect_type(self, text: str) -> DocumentType:
        return self._auto_detector.detect(text)

    def parse_page(self, document_type: DocumentType, file_name: str, page: int, raw_text: str):
        """Returns (resolved_type, records). Falls back to raw text if the
        structured parser finds nothing, so no page's content gets dropped."""
        resolved_type = document_type
        if document_type == DocumentType.AUTO_DETECT:
            resolved_type = self.detect_type(raw_text)

        if resolved_type == DocumentType.CUSTOM_OCR:
            return resolved_type, self._custom_parser.parse(file_name, page, raw_text)

        records = self.get_parser(resolved_type).parse(file_name, page, raw_text)

        if not records:
            return DocumentType.CUSTOM_OCR, self._custom_parser.parse(file_name, page, raw_text)

        return resolved_type, records
