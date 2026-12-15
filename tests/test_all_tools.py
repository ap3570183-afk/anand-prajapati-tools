import base64
import io
import json
import sys
import zipfile
from pathlib import Path

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image, ImageDraw
from pypdf import PdfReader
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.main import app  # noqa: E402

client = TestClient(app)


def make_sample_pdf(text_lines=None, with_image=False, pages=2) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    lines = text_lines or ["Anand Prajapati 2.0 Tools", "Invoice #1024", "Confidential SecretToken"]
    for p in range(pages):
        c.setFont("Helvetica", 14)
        for i, ln in enumerate(lines):
            c.drawString(72, 750 - i * 24, f"{ln} (Page {p + 1})")
        # Draw a simple table for pdfplumber
        c.line(72, 620, 400, 620)
        c.line(72, 595, 400, 595)
        c.line(72, 570, 400, 570)
        c.line(72, 620, 72, 570)
        c.line(220, 620, 220, 570)
        c.line(400, 620, 400, 570)
        c.setFont("Helvetica", 10)
        c.drawString(80, 603, "Item")
        c.drawString(230, 603, "Qty")
        c.drawString(80, 578, "Cooker")
        c.drawString(230, 578, "11")
        if with_image:
            img = Image.new("RGB", (80, 40), (37, 99, 235))
            from reportlab.lib.utils import ImageReader
            ib = io.BytesIO()
            img.save(ib, format="PNG")
            ib.seek(0)
            c.drawImage(ImageReader(ib), 72, 480, width=80, height=40)
        c.showPage()
    c.save()
    return buf.getvalue()


def make_sample_png(text="HELLO OCR 2026") -> bytes:
    img = Image.new("RGB", (480, 140), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.text((30, 55), text, fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_sample_docx() -> bytes:
    doc = DocxDocument()
    doc.add_heading("Sample DOCX Document", level=1)
    doc.add_paragraph("Testing Anand Prajapati 2.0 Tools DOCX to PDF conversion.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def make_sample_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["SKU", "Product", "Price"])
    ws.append(["MC-01", "Pressure Cooker 3L", 1499])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def run_all_tests():
    results = []

    def record(name, ok, detail=""):
        results.append((name, ok, detail))
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {name}" + (f" -> {detail}" if detail else ""))
        if not ok:
            raise AssertionError(f"{name} failed: {detail}")

    # 1. Health & Frontend
    r = client.get("/api/health")
    record("GET /api/health", r.status_code == 200 and r.json()["status"] == "ok")
    r = client.get("/api/capabilities")
    record("GET /api/capabilities", r.status_code == 200 and "eng" in r.json()["ocr_languages"])
    r = client.get("/")
    record("GET / (Frontend HTML)", r.status_code == 200 and "Anand Prajapati 2.0 Tools" in r.text)

    pdf_bytes = make_sample_pdf(with_image=True, pages=2)
    pdf_b_bytes = make_sample_pdf(text_lines=["Anand Prajapati 2.0 Tools", "Invoice #1025", "Modified"], pages=2)
    png_bytes = make_sample_png()

    # 2. Image to PDF (merge & separate)
    r = client.post(
        "/api/image-to-pdf",
        files=[("files", ("a.png", png_bytes, "image/png")), ("files", ("b.png", png_bytes, "image/png"))],
        data={"page_size": "a4", "orientation": "portrait", "mode": "merge"},
    )
    record("Image to PDF (merge)", r.status_code == 200 and len(PdfReader(io.BytesIO(r.content)).pages) == 2)

    r = client.post(
        "/api/image-to-pdf",
        files=[("files", ("a.png", png_bytes, "image/png")), ("files", ("b.png", png_bytes, "image/png"))],
        data={"mode": "separate"},
    )
    record("Image to PDF (separate ZIP)", r.status_code == 200 and zipfile.is_zipfile(io.BytesIO(r.content)))

    # 3. PDF to Image (PNG & Vector SVG)
    r = client.post("/api/pdf-to-image", files=[("files", ("doc.pdf", pdf_bytes, "application/pdf"))], data={"output_format": "png", "dpi": "150", "page_range": "1"})
    record("PDF to Image (PNG)", r.status_code == 200 and r.headers["content-type"].startswith("image/png"))
    r = client.post("/api/pdf-to-image", files=[("files", ("doc.pdf", pdf_bytes, "application/pdf"))], data={"output_format": "svg", "page_range": "1"})
    record("PDF to Image (Vector SVG)", r.status_code == 200 and b"<svg" in r.content)

    # 4. Document to PDF (DOCX, XLSX, MD, HTML)
    r = client.post("/api/doc-to-pdf", files=[("files", ("sample.docx", make_sample_docx(), "application/octet-stream"))])
    record("DOCX to PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))
    r = client.post("/api/doc-to-pdf", files=[("files", ("sample.xlsx", make_sample_xlsx(), "application/octet-stream"))])
    record("XLSX to PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))
    r = client.post("/api/doc-to-pdf", files=[("files", ("readme.md", b"# Title\n\nHello **Markdown**!", "text/markdown"))])
    record("Markdown to PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    # 5. PDF to Document (DOCX, XLSX, PPTX, TXT, MD, HTML, CSV)
    for fmt in ["docx", "xlsx", "pptx", "txt", "md", "html", "csv"]:
        r = client.post("/api/pdf-to-doc", files=[("files", ("doc.pdf", pdf_bytes, "application/pdf"))], data={"target_format": fmt})
        record(f"PDF to {fmt.upper()}", r.status_code == 200 and len(r.content) > 10)

    # 6. OCR Preview & Export
    r = client.post("/api/ocr/preview", files={"file": ("scan.png", png_bytes, "image/png")}, data={"lang": "eng"})
    record("OCR Preview", r.status_code == 200 and "pages" in r.json())
    r = client.post("/api/ocr/export", files={"file": ("scan.png", png_bytes, "image/png")}, data={"output_format": "pdf", "lang": "eng"})
    record("OCR Export Searchable PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    # 7. Advanced PDF Editor
    r = client.post("/api/editor/inspect", files={"file": ("doc.pdf", pdf_bytes, "application/pdf")})
    insp = r.json()
    record("Editor Inspect", r.status_code == 200 and insp["page_count"] == 2 and len(insp["pages"][0]["text_elements"]) > 0)
    spec = {
        "find_replace": [{"find": "Invoice #1024", "replace": "Invoice #9999"}],
        "pages": [
            {
                "source_page_index": 0,
                "rotate": 0,
                "cover_boxes": [],
                "elements": [
                    {"type": "text", "x": 72, "y": 400, "width": 200, "text": "Added by Editor", "font_family": "Helvetica", "font_size": 14, "color": "#2563eb", "bold": True},
                    {"type": "rect", "x": 72, "y": 430, "width": 120, "height": 30, "stroke": "#16a34a", "stroke_width": 2},
                ],
            },
            {"source_page_index": -1, "width_pt": 595.28, "height_pt": 841.89, "elements": [{"type": "text", "x": 72, "y": 100, "text": "New Blank Page"}]},
        ],
    }
    r = client.post("/api/editor/apply", files={"file": ("doc.pdf", pdf_bytes, "application/pdf")}, data={"spec_json": json.dumps(spec)})
    record("Editor Apply", r.status_code == 200 and len(PdfReader(io.BytesIO(r.content)).pages) == 2)

    # 8. All 24 PDF Utilities
    r = client.post("/api/pdf/merge", files=[("files", ("a.pdf", pdf_bytes, "application/pdf")), ("files", ("b.pdf", pdf_b_bytes, "application/pdf"))])
    record("Merge PDF", r.status_code == 200 and len(PdfReader(io.BytesIO(r.content)).pages) == 4)

    r = client.post("/api/pdf/split", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"mode": "all"})
    record("Split PDF", r.status_code == 200 and zipfile.is_zipfile(io.BytesIO(r.content)))

    r = client.post("/api/pdf/compress", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"preset": "ebook"})
    record("Compress PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    r = client.post("/api/pdf/organise", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"pages_json": '[{"page_index":1,"rotate":90},{"page_index":0,"rotate":0}]'})
    record("Organise PDF", r.status_code == 200 and len(PdfReader(io.BytesIO(r.content)).pages) == 2)

    r = client.post("/api/pdf/rotate", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"angle": "90"})
    record("Rotate PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    r = client.post("/api/pdf/crop", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"top_pct": "5", "left_pct": "5"})
    record("Crop PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    r = client.post("/api/pdf/repair", files={"file": ("a.pdf", pdf_bytes, "application/pdf")})
    record("Repair PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    r = client.post("/api/pdf/extract-pages", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"page_range": "2"})
    record("Extract Pages", r.status_code == 200 and len(PdfReader(io.BytesIO(r.content)).pages) == 1)

    r = client.post("/api/pdf/extract-images", files={"file": ("a.pdf", pdf_bytes, "application/pdf")})
    record("Extract Images", r.status_code == 200 and len(r.content) > 100)

    r = client.post("/api/pdf/extract-text", files={"file": ("a.pdf", pdf_bytes, "application/pdf")})
    record("Extract Text", r.status_code == 200 and b"Anand Prajapati" in r.content)

    r = client.post("/api/pdf/page-numbers", files={"file": ("a.pdf", pdf_bytes, "application/pdf")})
    record("Add Page Numbers", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    r = client.post("/api/pdf/watermark", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"text": "DRAFT"})
    wm_pdf = r.content
    record("Add Watermark", r.status_code == 200 and wm_pdf.startswith(b"%PDF-"))

    r = client.post("/api/pdf/remove-watermark", files={"file": ("wm.pdf", wm_pdf, "application/pdf")}, data={"target_text": "DRAFT"})
    record("Remove Watermark", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    r = client.post("/api/pdf/protect", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"user_password": "secret"})
    enc_pdf = r.content
    record("Protect PDF", r.status_code == 200 and b"/Encrypt" in enc_pdf)

    r = client.post("/api/pdf/unlock", files={"file": ("enc.pdf", enc_pdf, "application/pdf")}, data={"password": "secret"})
    record("Unlock PDF", r.status_code == 200 and not PdfReader(io.BytesIO(r.content)).is_encrypted)

    r = client.post("/api/pdf/flatten", files={"file": ("a.pdf", pdf_bytes, "application/pdf")})
    record("Flatten PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    r = client.post("/api/pdf/create-form", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"fields_json": '[{"page":1,"name":"client","type":"text","x":72,"y":650,"width":180,"height":24}]'})
    form_pdf = r.content
    record("Create PDF Form", r.status_code == 200 and form_pdf.startswith(b"%PDF-"))

    r = client.post("/api/pdf/fill-form", files={"file": ("form.pdf", form_pdf, "application/pdf")}, data={"values_json": '{"client":"Anand"}'})
    record("Fill PDF Form", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    sig_b64 = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
    r = client.post("/api/pdf/sign", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"signature_data_url": sig_b64, "signer_name": "Anand Prajapati"})
    record("Sign PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    r = client.post("/api/pdf/redact", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"keywords_csv": "SecretToken", "permanent_rasterize": "true"})
    record("Redact PDF", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    r = client.post("/api/pdf/compare", files={"file_a": ("a.pdf", pdf_bytes, "application/pdf"), "file_b": ("b.pdf", pdf_b_bytes, "application/pdf")})
    record("Compare PDFs", r.status_code == 200 and zipfile.is_zipfile(io.BytesIO(r.content)))

    r = client.post("/api/pdf/pdfa", files={"file": ("a.pdf", pdf_bytes, "application/pdf")})
    record("Convert to PDF/A", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    r = client.post("/api/pdf/metadata", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"title": "AP Test", "author": "Anand Prajapati"})
    meta_reader = PdfReader(io.BytesIO(r.content))
    record("Edit PDF Metadata", r.status_code == 200 and meta_reader.metadata.get("/Title") == "AP Test")

    r = client.post("/api/pdf/resize", files={"file": ("a.pdf", pdf_bytes, "application/pdf")}, data={"page_size": "letter"})
    record("Resize PDF Pages", r.status_code == 200 and r.content.startswith(b"%PDF-"))

    print(f"\nALL {len(results)} END-TO-END TESTS PASSED!")


if __name__ == "__main__":
    run_all_tests()
