# QA Report, Cost Breakdown & Known Limitations

## 1. Testing & Quality Assurance Report
- **Test Suite**: `tests/test_all_tools.py`
- **Result**: **45 / 45 End-to-End Integration Tests Passed** against real generated PDF, PNG, DOCX, XLSX, Markdown, and encrypted/form/watermarked files.
- **Verified Flows**: Health & Capabilities API, Frontend HTML serving, Image↔PDF (merge, separate ZIP, PNG, Vector SVG), Document↔PDF (DOCX, XLSX, MD, PPTX, TXT, HTML, CSV), OCR Preview & Searchable PDF Export, Advanced PDF Editor (Inspect + Content-Stream Find/Replace + Vector Overlay + Blank Page), and all 24 PDF utilities.

## 2. Hosting & Maintenance Cost Breakdown
- **Self-Hosted (Local / Home Server / Existing VPS via Docker)**: **\$0/month** (unlimited CPU/RAM based on your hardware).
- **Render.com Free Tier (`render.yaml`)**: **\$0/month** (512 MB RAM, sleeps after 15 min inactivity; suitable for personal single-user use, though heavy LibreOffice/Ghostscript jobs may need the \$7/month Starter plan with 512 MB–2 GB RAM).
- **Railway / Fly.io**: **\$5–\$10/month** for always-on container with 1–2 GB RAM.
- **Domain (Optional)**: ~\$10–\$15/year if a custom domain is desired.

## 3. Known Limitations & Future Improvements
1. **Complex / Subsetted PDF Fonts in Editor**: PDFs with heavily subsetted custom fonts cannot always be edited purely via `Tj`/`TJ` stream string replacement; the editor automatically falls back to surgical whiteout + vector text replacement.
2. **HEIC / AVIF / Exotic Image Codecs**: Supported in production Docker builds when `libheif` / `pillow-heif` / `cairosvg` are included; in minimal environments without those codecs, standard formats (JPG, PNG, WEBP, TIFF, BMP, GIF, ICO) work natively.
3. **Hindi & Regional Indian OCR**: Enabled in the production `Dockerfile` via `tesseract-ocr-hin` (and additional `tesseract-ocr-<lang>` packs can be added in one line).
4. **Public Cloud Deployment**: Deploying to a live public HTTPS URL requires your cloud provider account/API credentials (e.g., GitHub + Render/Railway) and your approval before provisioning.
