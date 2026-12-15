# Application Architecture — Anand Prajapati 2.0 Tools

## 1. High-Level Architecture
- **Frontend (`app/static/`)**: Modular ES6 JavaScript (`app.js`, `editor.js`, `tools-registry.js`) + responsive CSS (`styles.css`) with Light/Dark themes, drag-and-drop upload queue, XHR progress tracking, Signature Canvas Pad, OCR Review Editor, and full-screen Advanced PDF Editor Canvas.
- **API Layer (`app/routers/api.py`)**: FastAPI REST endpoints under `/api/*` handling multipart file uploads, parameter validation, and streaming `FileResponse` downloads.
- **Processing Engines (`app/engines/`)**:
  - `image_pdf.py`: Pillow + ReportLab + pypdfium2 + Poppler (`pdftocairo -svg`) + FFmpeg codec fallback.
  - `doc_pdf.py`: LibreOffice Headless (`-env:UserInstallation` isolated profiles) + WeasyPrint + Markdown + `pdfplumber` + `python-docx` + `openpyxl` + `python-pptx` + Tesseract OCR fallback.
  - `pdf_editor.py`: `pdfplumber` coordinate/font inspection + `pypdf.generic.ContentStream` operator editing + ReportLab vector/AcroForm/hyperlink composition.
  - `ocr_engine.py`: OpenCV grayscale/denoise/Otsu preprocessing + Tesseract OCR (`eng`, `hin`, multilingual) + Searchable PDF/DOCX/TXT export.
  - `pdf_tools.py`: 24 specialized utilities powered by `pypdf`, `qpdf`, `gs` (Ghostscript), `pdfplumber`, `pypdfium2`, and `PIL`.

## 2. Privacy & Security Design
- **Zero Permanent Storage**: Every request creates an isolated temporary directory under `/tmp/ap_tools_jobs/job_<uuid>`.
- **Automatic Cleanup**: FastAPI `BackgroundTask` (`cleanup_task`) deletes the entire job directory immediately after the response finishes streaming.
- **Input & Process Hardening**: Filenames are sanitized against path traversal; PDF headers (`%PDF-`) are validated; subprocesses run with strict timeouts and isolated `HOME=/tmp` environments.
