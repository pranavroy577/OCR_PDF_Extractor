# PDF/Image to Excel Extractor

A professional desktop application that extracts structured data from PDF files
and images (scanned documents, ID cards, invoices, receipts, bank statements,
and more) into a clean, formatted Excel spreadsheet.

Digital PDFs are read directly via their text layer (fast, 100% accurate).
Scanned PDFs and images are processed through an image-cleanup pipeline and
then read using EasyOCR.

---

## Features

- **Multi-format input:** Digital PDF, scanned PDF, JPG, JPEG, PNG, TIFF, BMP
- **Smart extraction:** Native text extraction for digital PDFs; automatic
  OCR fallback for scanned pages/images
- **Image preprocessing pipeline:** grayscale, denoise, contrast (CLAHE),
  sharpen, orientation correction, and deskew — all automatic
- **10 extraction templates:** Auto Detect, Voter List, Aadhaar Card, PAN
  Card, Passport, Driving Licence, Invoice, Receipt, Bank Statement, Custom OCR
- **Auto Detect mode:** identifies the document type per page from
  characteristic keywords/layout
- **Batch processing:** select any mix of PDFs/images, all output rows are
  written into a single consolidated `.xlsx` workbook
- **Formatted Excel output:** bold headers, frozen header row, auto-filters,
  auto-fit column widths
- **Modern GUI:** built with CustomTkinter — drag & drop, live preview,
  progress bar, processing log, cancel support
- **Responsive & memory-safe:** pages are streamed one at a time; OCR runs
  on a background thread so the UI never freezes
- **Robust error handling:** corrupted PDFs, password-protected PDFs, empty
  pages, unsupported files, and OCR failures are all caught and logged —
  the batch keeps going

---

## Project Structure

```
OCR_PDF_Extractor/
│
├── app.py                # Application entry point
├── gui.py                # CustomTkinter GUI (drag & drop, preview, progress)
├── extraction_engine.py  # Orchestrates the full pipeline for a batch
├── pdf_processor.py      # PyMuPDF-based PDF reading & page rasterization
├── image_processor.py    # OpenCV-based image preprocessing pipeline
├── ocr_engine.py          # EasyOCR wrapper
├── parser.py              # Template-specific structured-field parsers + auto-detect
├── excel_export.py        # openpyxl-based formatted workbook builder
├── utils.py                # Shared types, logging, file helpers
├── requirements.txt
├── README.md
│
├── output/    # Default location for generated .xlsx files
├── assets/    # Icons / static assets used by the GUI
└── temp/      # Scratch space for rendered pages & logs (auto-cleaned)
```

### Module responsibilities

| Module | Responsibility |
|---|---|
| `utils.py` | Shared dataclasses (`DocumentType`, `ExtractionRecord`, `RawTextRecord`), logging setup, file-type checks, path helpers |
| `pdf_processor.py` | Opens PDFs safely (handles corruption/passwords), detects digital vs. scanned pages, extracts native text, rasterizes pages for OCR |
| `image_processor.py` | Grayscale → denoise → contrast → sharpen → orientation fix → deskew pipeline |
| `ocr_engine.py` | Lazily-loaded EasyOCR wrapper, reading-order sorting of detected text |
| `parser.py` | One parser class per document template + `AutoDetector` + `ParserFactory` |
| `excel_export.py` | Builds the formatted `.xlsx` workbook (structured + raw-text sheets) |
| `extraction_engine.py` | UI-agnostic orchestrator that wires the above together for a batch, with progress/log/preview callbacks and cancellation support |
| `gui.py` | CustomTkinter desktop UI; runs `extraction_engine` on a background thread |
| `app.py` | Entry point — launches the GUI |

---

## Installation

### Quickest way (Windows)

1. Make sure Python 3.9+ is installed ([python.org/downloads](https://www.python.org/downloads/)) — during install, check **"Add python.exe to PATH"**.
2. Double-click **`setup.bat`**. This creates the virtual environment and installs everything (one-time, takes a few minutes).
3. From then on, just double-click **`run.bat`** to launch the app. No typing commands.

### Quickest way (macOS / Linux)

```bash
./setup.sh    # one-time
./run.sh      # every time after
```

### Manual way (any OS, if you'd rather run the commands yourself)

1. **Python 3.9+** is required.

2. Install system-level Tkinter if it isn't already bundled with your Python:

   ```bash
   # Debian/Ubuntu
   sudo apt-get install python3-tk

   # macOS (Homebrew Python already includes Tk)
   # Windows: Tk ships with the official python.org installer
   ```

3. (Recommended) Create and activate a virtual environment, so these
   dependencies stay isolated from other Python projects:

   ```bash
   # Windows (PowerShell)
   python -m venv venv
   venv\Scripts\activate

   # macOS / Linux
   python3 -m venv venv
   source venv/bin/activate
   ```

   Your prompt should now be prefixed with `(venv)`. You'll need to run the
   activate command again each time you reopen a terminal to work on this
   project — the venv doesn't stay active between sessions.

4. Install Python dependencies:

   ```bash
   pip install -r requirements.txt
   ```

   > **Note:** EasyOCR depends on PyTorch. The first `pip install` may take
   > a few minutes, and EasyOCR will download its model weights (a few
   > hundred MB) the first time OCR actually runs.

---

## Usage

Launch the application:

```bash
# Windows: double-click run.bat, or:
python app.py

# macOS/Linux: ./run.sh, or:
python app.py
```

1. **Add files** — click **Browse Files**, or drag & drop PDFs/images onto
   the drop zone.
2. **Choose a template** — pick a specific document type, or leave
   **Auto Detect** selected to let the app infer it per page.
3. **Choose an output folder** — defaults to the `output/` folder.
4. Click **Convert to Excel**. Progress, live preview rows, and a
   processing log update in real time. Click **Cancel** at any time to stop
   after the current page.
5. When finished, a summary dialog shows how many files/pages/records were
   processed, and the `.xlsx` file is saved to your chosen output folder.

---

## Excel Output Format

Every batch produces **one workbook** with up to two sheets:

**"Structured Data"** (used for Voter List, Aadhaar, PAN, Passport, Driving
Licence, Invoice, Receipt, Bank Statement):

| File Name | Page | Serial Number | ID / EPIC Number | Name | Relation Name | House Number | Age | Gender |
|---|---|---|---|---|---|---|---|---|

**"Raw OCR Data"** (used for Custom OCR mode, or any page that didn't match
a structured template):

| File Name | Page | Extracted Text |
|---|---|---|

Both sheets have bold headers, a frozen header row, auto-filter dropdowns,
and auto-fit column widths.

---

## Extending with a New Template

1. Add the new template name to `DocumentType` in `utils.py`.
2. Create a new `class MyDocParser(BaseParser)` in `parser.py` implementing
   `parse(self, file_name, page, raw_text) -> List[ExtractionRecord]`.
3. Register it in `ParserFactory.__init__`'s `self._parsers` dict.
4. (Optional) Add keyword patterns to `AutoDetector._KEYWORD_SCORES` so
   Auto Detect can recognize it.

No other module needs to change — `extraction_engine.py`, `excel_export.py`,
and `gui.py` all work with any `DocumentType` automatically.

---

## Known Limitations

- OCR accuracy depends on scan quality; extremely low-resolution or heavily
  skewed scans may still produce incomplete extractions.
- The structured parsers use layout heuristics/regex tuned to common
  Indian government-document and business-document formats — highly
  non-standard layouts may fall back to raw text (Custom OCR) automatically
  rather than losing data.
- Orientation correction (`pytesseract.image_to_osd`) requires the
  Tesseract OCR binary to be installed on the system and on `PATH`. If it
  isn't available, orientation correction is skipped gracefully and only
  fine-angle deskewing runs.

---

## License

Provided as-is for internal/professional use.
