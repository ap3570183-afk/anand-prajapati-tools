# Anand Prajapati 2.0 Tools

**"All Your Document Tools. One Powerful Platform."**

A full-stack, privacy-first, unlimited PDF, Image & Document Management Platform built with **FastAPI**, **Python 3.11**, **LibreOffice Headless**, **Ghostscript**, **qpdf**, **Poppler**, **Tesseract OCR**, and a responsive **HTML5/CSS/JS** workspace with an interactive **Advanced PDF Editor**.

---

## Features & Categories
1. **Convert to PDF:** Image to PDF (JPG, PNG, WEBP, BMP, TIFF, GIF, ICO, JFIF, JP2; merge or separate ZIP, rotate, crop, margins, A4/A3/A5/Letter/Legal/Custom/Original), Document to PDF (DOC, DOCX, XLS, XLSX, PPT, PPTX, ODT, ODS, ODP, RTF, TXT, CSV, Markdown, HTML, EPUB).
2. **Convert from PDF:** PDF to Image (PNG, JPG, WEBP, TIFF, BMP, GIF, ICO, and Vector SVG; 72–600 DPI, page ranges, transparent background), PDF to Word (DOCX + OCR fallback), PDF to Excel (XLSX table extraction), PDF to PowerPoint (PPTX), PDF to TXT / HTML / MD / CSV / RTF / ODT.
3. **Edit PDF:** Advanced PDF Editor (content-stream find/replace, clickable existing text editing, add text/hyperlinks, images, shapes, layers, undo/redo, zoom, page add/duplicate/delete/reorder/rotate), Add Watermark, Add Page Numbers, Sign PDF (draw signature pad), Crop PDF.
4. **Organise PDF:** Merge PDF, Split PDF (all, range, every N pages), Organise PDF, Rotate PDF, Extract Pages, Resize PDF Pages.
5. **Image Tools:** Batch Image Converter, Resizer, Compressor, Rotator & Cropper.
6. **Document Tools:** Extract Text, Extract Embedded Images, Compress PDF (Ghostscript).
7. **PDF Security:** Password Protect (AES-256), Unlock PDF, Permanent Redaction (operator removal + raster flatten), Remove Watermark.
8. **OCR Tools:** OCR Scanner with preprocessing, editable text review before export, Searchable PDF / DOCX / TXT export.
9. **Advanced Tools:** Repair PDF, Flatten PDF, Create PDF Forms (AcroForm), Fill PDF Forms, Compare PDFs (text + visual diff), Convert to PDF/A-2, Edit PDF Metadata.

---

## Local Installation

### Prerequisites
- Python 3.11+
- System packages: `libreoffice`, `ghostscript`, `qpdf`, `poppler-utils`, `tesseract-ocr` (`tesseract-ocr-eng`, `tesseract-ocr-hin`), `ffmpeg`

### Run Locally
```bash
git clone <your-repo-url>
cd anand-prajapati-tools
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
Open **http://localhost:8000** in any modern browser.

### Run End-to-End Tests
```bash
python3 tests/test_all_tools.py
```

---

## Docker & Cloud Deployment

### Self-Hosted Docker
```bash
docker compose up --build -d
```

### Render.com (Free / Low-Cost)
1. Push this repository to GitHub.
2. In Render, choose **New + -> Blueprint** and select this repository (`render.yaml` is included).
3. Render builds the `Dockerfile` (including LibreOffice, Ghostscript, qpdf, Poppler, and Tesseract `eng` + `hin`) and exposes a public HTTPS URL.
