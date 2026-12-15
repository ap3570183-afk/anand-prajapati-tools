# Supported File Format Compatibility Matrix

| Category | Formats | Engine | Notes |
| :--- | :--- | :--- | :--- |
| **Image -> PDF** | JPG, JPEG, PNG, WEBP, BMP, TIFF, GIF, ICO, JFIF, JP2 | Pillow + ReportLab | Full support; HEIC/AVIF/SVG require `cairosvg`/`pillow-heif` or FFmpeg codecs in Docker. |
| **PDF -> Image** | PNG, JPG, WEBP, TIFF, BMP, GIF, ICO, SVG | pypdfium2 + Pillow + pdftocairo | PNG/WEBP/TIFF/JPG/BMP/GIF/ICO are raster (72–600 DPI); SVG is true vector via `pdftocairo`. |
| **Document -> PDF** | DOC, DOCX, XLS, XLSX, PPT, PPTX, ODT, ODS, ODP, RTF, TXT, CSV, MD, HTML, EPUB | LibreOffice Headless + WeasyPrint | Preserves tables, styles, and layout; MD/HTML/EPUB rendered via WeasyPrint. |
| **PDF -> Document** | DOCX, XLSX, PPTX, TXT, MD, HTML, CSV, RTF, ODT | pdfplumber + python-docx + openpyxl + python-pptx + LibreOffice | Automatic OCR fallback for scanned PDFs when `use_ocr=true`. |
| **OCR Languages** | English (`eng`), Hindi (`hin` in Docker) | Tesseract 5 + OpenCV | Docker image installs `tesseract-ocr-eng` and `tesseract-ocr-hin`. |
