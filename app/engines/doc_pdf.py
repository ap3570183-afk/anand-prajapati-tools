import csv
import html as html_lib
import io
import zipfile
from pathlib import Path
from typing import List, Optional

import markdown as md_lib
import openpyxl
import pdfplumber
import pypdfium2 as pdfium
import pytesseract
import weasyprint
from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from docx.shared import Inches, Pt
from openpyxl.styles import Font as XlFont, PatternFill
from PIL import Image
from pptx import Presentation
from pptx.util import Inches as PptInches

from app.utils.security import run_libreoffice_convert


LIBREOFFICE_DOC_EXTS = {
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".odt", ".ods", ".odp", ".rtf", ".txt", ".csv"
}


def _html_to_pdf(html_content: str, out_pdf: Path, base_url: Optional[str] = None) -> Path:
    wrapped = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  @page {{ size: A4; margin: 18mm; }}
  body {{ font-family: 'DejaVu Sans', Arial, sans-serif; font-size: 10.5pt; line-height: 1.55; color: #1e293b; }}
  h1, h2, h3, h4 {{ color: #0f172a; margin-top: 1.1em; margin-bottom: 0.4em; }}
  table {{ border-collapse: collapse; width: 100%; margin: 12px 0; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; font-size: 9.5pt; }}
  th {{ background: #f1f5f9; font-weight: 700; }}
  pre, code {{ background: #f8fafc; padding: 2px 5px; border-radius: 4px; font-family: monospace; font-size: 9pt; }}
  pre {{ padding: 10px; overflow-x: auto; }}
  img {{ max-width: 100%; height: auto; }}
</style>
</head>
<body>{html_content}</body>
</html>"""
    weasyprint.HTML(string=wrapped, base_url=base_url).write_pdf(str(out_pdf))
    return out_pdf


def _epub_to_pdf(epub_path: Path, out_pdf: Path) -> Path:
    chapters_html: List[str] = []
    with zipfile.ZipFile(epub_path, "r") as zf:
        html_names = sorted(
            [n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")) and "nav" not in n.lower()]
        )
        for name in html_names:
            raw = zf.read(name).decode("utf-8", errors="replace")
            soup = BeautifulSoup(raw, "lxml")
            body = soup.body
            chapters_html.append(str(body) if body else raw)
    combined = "<div style='page-break-after: always;'></div>".join(chapters_html)
    return _html_to_pdf(combined or "<p>Empty EPUB</p>", out_pdf)


def doc_to_pdf(doc_paths: List[Path], out_dir: Path) -> Path:
    outputs: List[Path] = []
    for doc_path in doc_paths:
        ext = doc_path.suffix.lower()
        out_pdf = out_dir / f"{doc_path.stem}.pdf"
        if ext in LIBREOFFICE_DOC_EXTS:
            converted = run_libreoffice_convert(doc_path, out_dir, "pdf")
            outputs.append(converted)
        elif ext in (".md", ".markdown"):
            text = doc_path.read_text(encoding="utf-8", errors="replace")
            body_html = md_lib.markdown(text, extensions=["tables", "fenced_code", "toc"])
            outputs.append(_html_to_pdf(body_html, out_pdf))
        elif ext in (".html", ".htm"):
            raw_html = doc_path.read_text(encoding="utf-8", errors="replace")
            weasyprint.HTML(string=raw_html, base_url=str(doc_path.parent)).write_pdf(str(out_pdf))
            outputs.append(out_pdf)
        elif ext == ".epub":
            outputs.append(_epub_to_pdf(doc_path, out_pdf))
        else:
            # Attempt LibreOffice fallback
            converted = run_libreoffice_convert(doc_path, out_dir, "pdf")
            outputs.append(converted)

    if len(outputs) == 1:
        return outputs[0]

    zip_path = out_dir / "documents_to_pdf.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in outputs:
            zf.write(f, arcname=f.name)
    return zip_path


def _extract_page_text_with_ocr_fallback(page, pdf_path: Path, page_idx: int, use_ocr: bool, ocr_lang: str) -> str:
    txt = page.extract_text(layout=False) or ""
    if txt.strip() or not use_ocr:
        return txt
    doc = pdfium.PdfDocument(str(pdf_path))
    pil_img = doc[page_idx].render(scale=200 / 72.0).to_pil()
    doc.close()
    try:
        return pytesseract.image_to_string(pil_img, lang=ocr_lang)
    except Exception:
        return pytesseract.image_to_string(pil_img, lang="eng")


def _pdf_to_docx(pdf_path: Path, out_docx: Path, use_ocr: bool = True, ocr_lang: str = "eng") -> Path:
    doc = DocxDocument()
    pdfium_doc = pdfium.PdfDocument(str(pdf_path))
    with pdfplumber.open(str(pdf_path)) as pdf:
        for idx, page in enumerate(pdf.pages):
            if idx > 0:
                doc.add_page_break()

            tables = page.extract_tables() or []
            txt = _extract_page_text_with_ocr_fallback(page, pdf_path, idx, use_ocr, ocr_lang)

            if txt.strip():
                for para in txt.split("\n\n"):
                    p = doc.add_paragraph(para.strip())
                    for run in p.runs:
                        run.font.size = Pt(10.5)

            for tbl in tables:
                if not tbl or not tbl[0]:
                    continue
                ncols = max(len(r) for r in tbl)
                word_tbl = doc.add_table(rows=len(tbl), cols=ncols)
                word_tbl.style = "Table Grid"
                for r_i, row in enumerate(tbl):
                    for c_i in range(ncols):
                        val = row[c_i] if c_i < len(row) and row[c_i] is not None else ""
                        word_tbl.cell(r_i, c_i).text = str(val).strip()

            # If scanned page had no text & no tables, also embed rendered image if OCR returned empty
            if not txt.strip() and not tables:
                img_buf = io.BytesIO()
                pdfium_doc[idx].render(scale=150 / 72.0).to_pil().save(img_buf, format="PNG")
                img_buf.seek(0)
                doc.add_picture(img_buf, width=Inches(6.2))
    pdfium_doc.close()
    doc.save(str(out_docx))
    return out_docx


def _pdf_to_xlsx(pdf_path: Path, out_xlsx: Path) -> Path:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = XlFont(color="FFFFFF", bold=True)

    with pdfplumber.open(str(pdf_path)) as pdf:
        sheet_count = 0
        for idx, page in enumerate(pdf.pages):
            tables = page.extract_tables() or []
            if tables:
                for t_idx, tbl in enumerate(tables):
                    sheet_count += 1
                    ws = wb.create_sheet(title=f"P{idx + 1}_T{t_idx + 1}"[:31])
                    for r_i, row in enumerate(tbl, start=1):
                        for c_i, val in enumerate(row, start=1):
                            cell = ws.cell(row=r_i, column=c_i, value=(val or "").strip())
                            if r_i == 1:
                                cell.fill = header_fill
                                cell.font = header_font
            else:
                txt = page.extract_text() or ""
                if txt.strip():
                    sheet_count += 1
                    ws = wb.create_sheet(title=f"Page_{idx + 1}"[:31])
                    for r_i, line in enumerate(txt.splitlines(), start=1):
                        ws.cell(row=r_i, column=1, value=line)

        if sheet_count == 0:
            ws = wb.create_sheet(title="Empty")
            ws.cell(row=1, column=1, value="No selectable text or tables found in PDF.")

    wb.save(str(out_xlsx))
    return out_xlsx


def _pdf_to_pptx(pdf_path: Path, out_pptx: Path) -> Path:
    prs = Presentation()
    prs.slide_width = PptInches(13.333)
    prs.slide_height = PptInches(7.5)
    blank_layout = prs.slide_layouts[6]

    pdfium_doc = pdfium.PdfDocument(str(pdf_path))
    with pdfplumber.open(str(pdf_path)) as pdf:
        for idx, page in enumerate(pdf.pages):
            slide = prs.slides.add_slide(blank_layout)
            pil_img = pdfium_doc[idx].render(scale=150 / 72.0).to_pil()
            img_buf = io.BytesIO()
            pil_img.save(img_buf, format="PNG")
            img_buf.seek(0)

            iw, ih = pil_img.size
            max_w, max_h = 13.333, 7.5
            scale = min(max_w / iw, max_h / ih)
            w_in, h_in = iw * scale, ih * scale
            left = (max_w - w_in) / 2.0
            top = (max_h - h_in) / 2.0
            slide.shapes.add_picture(img_buf, PptInches(left), PptInches(top), width=PptInches(w_in), height=PptInches(h_in))

            txt = page.extract_text() or ""
            if txt.strip():
                slide.notes_slide.notes_text_frame.text = txt
    pdfium_doc.close()
    prs.save(str(out_pptx))
    return out_pptx


def _pdf_to_text_formats(pdf_path: Path, out_dir: Path, fmt: str, use_ocr: bool, ocr_lang: str) -> Path:
    pages_text: List[str] = []
    all_rows: List[List[str]] = []

    with pdfplumber.open(str(pdf_path)) as pdf:
        for idx, page in enumerate(pdf.pages):
            txt = _extract_page_text_with_ocr_fallback(page, pdf_path, idx, use_ocr, ocr_lang)
            pages_text.append(txt)
            tables = page.extract_tables() or []
            for tbl in tables:
                for row in tbl:
                    all_rows.append([(c or "").strip() for c in row])

    if fmt == "txt":
        out = out_dir / f"{pdf_path.stem}.txt"
        out.write_text("\n\n--- Page Break ---\n\n".join(pages_text), encoding="utf-8")
        return out

    if fmt == "md":
        out = out_dir / f"{pdf_path.stem}.md"
        md_parts = [f"## Page {i + 1}\n\n{t.strip()}" for i, t in enumerate(pages_text)]
        out.write_text("\n\n".join(md_parts), encoding="utf-8")
        return out

    if fmt == "csv":
        out = out_dir / f"{pdf_path.stem}.csv"
        with open(out, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if all_rows:
                writer.writerows(all_rows)
            else:
                for i, t in enumerate(pages_text, start=1):
                    for line in t.splitlines():
                        writer.writerow([i, line])
        return out

    if fmt == "html":
        out = out_dir / f"{pdf_path.stem}.html"
        sections = []
        for i, t in enumerate(pages_text, start=1):
            escaped = html_lib.escape(t).replace("\n", "<br>\n")
            sections.append(f"<section><h2>Page {i}</h2><p>{escaped}</p></section>")
        out.write_text(
            f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html_lib.escape(pdf_path.stem)}</title>"
            "<style>body{font-family:system-ui,sans-serif;max-width:860px;margin:40px auto;line-height:1.6;color:#1e293b;}"
            "section{margin-bottom:32px;padding-bottom:24px;border-bottom:1px solid #e2e8f0;}</style></head>"
            f"<body><h1>{html_lib.escape(pdf_path.stem)}</h1>{''.join(sections)}</body></html>",
            encoding="utf-8",
        )
        return out

    if fmt in ("rtf", "odt"):
        docx_tmp = out_dir / f"{pdf_path.stem}_tmp.docx"
        _pdf_to_docx(pdf_path, docx_tmp, use_ocr=use_ocr, ocr_lang=ocr_lang)
        converted = run_libreoffice_convert(docx_tmp, out_dir, fmt)
        final_out = out_dir / f"{pdf_path.stem}.{fmt}"
        if converted != final_out:
            converted.rename(final_out)
        return final_out

    raise ValueError(f"Unsupported target format: {fmt}")


def pdf_to_document(
    pdf_paths: List[Path],
    out_dir: Path,
    target_format: str = "docx",
    use_ocr: bool = True,
    ocr_lang: str = "eng",
) -> Path:
    fmt = target_format.lower().strip().lstrip(".")
    outputs: List[Path] = []

    for pdf_path in pdf_paths:
        if fmt == "docx":
            outputs.append(_pdf_to_docx(pdf_path, out_dir / f"{pdf_path.stem}.docx", use_ocr, ocr_lang))
        elif fmt == "xlsx":
            outputs.append(_pdf_to_xlsx(pdf_path, out_dir / f"{pdf_path.stem}.xlsx"))
        elif fmt == "pptx":
            outputs.append(_pdf_to_pptx(pdf_path, out_dir / f"{pdf_path.stem}.pptx"))
        elif fmt in ("txt", "md", "csv", "html", "rtf", "odt"):
            outputs.append(_pdf_to_text_formats(pdf_path, out_dir, fmt, use_ocr, ocr_lang))
        else:
            raise ValueError(f"Unsupported PDF-to-Document output format: {fmt}")

    if len(outputs) == 1:
        return outputs[0]

    zip_path = out_dir / f"pdf_to_{fmt}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in outputs:
            zf.write(f, arcname=f.name)
    return zip_path
