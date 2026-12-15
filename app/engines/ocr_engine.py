import io
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytesseract
from docx import Document as DocxDocument
from PIL import Image
from pypdf import PdfReader, PdfWriter

from app.utils.security import run_cmd


def get_available_ocr_languages() -> List[str]:
    try:
        res = run_cmd(["tesseract", "--list-langs"], timeout=10)
        lines = [l.strip() for l in res.stdout.splitlines() if l.strip() and not l.startswith("List of")]
        return lines or ["eng"]
    except Exception:
        return ["eng"]


def _preprocess_pil_for_ocr(pil_img: Image.Image, enhance: bool = True) -> Image.Image:
    if not enhance:
        return pil_img.convert("RGB")
    arr = np.array(pil_img.convert("RGB"))
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    # Mild denoise + Otsu threshold for crisp printed/scanned text
    denoised = cv2.fastNlMeansDenoising(gray, h=10)
    _, thresh = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return Image.fromarray(thresh)


def _resolve_lang(requested_lang: str) -> str:
    avail = set(get_available_ocr_languages())
    parts = [p.strip() for p in requested_lang.split("+") if p.strip()]
    valid = [p for p in parts if p in avail]
    return "+".join(valid) if valid else ("eng" if "eng" in avail else next(iter(avail), "eng"))


def extract_ocr_preview(
    file_path: Path,
    lang: str = "eng",
    enhance: bool = True,
    dpi: int = 200,
) -> Dict:
    eff_lang = _resolve_lang(lang)
    avail = get_available_ocr_languages()
    pages_out: List[Dict] = []

    if file_path.suffix.lower() == ".pdf":
        doc = pdfium.PdfDocument(str(file_path))
        scale = dpi / 72.0
        for idx in range(len(doc)):
            pil_img = doc[idx].render(scale=scale).to_pil()
            proc_img = _preprocess_pil_for_ocr(pil_img, enhance=enhance)
            text = pytesseract.image_to_string(proc_img, lang=eff_lang)
            pages_out.append({"page": idx + 1, "text": text})
        doc.close()
    else:
        pil_img = Image.open(file_path)
        proc_img = _preprocess_pil_for_ocr(pil_img, enhance=enhance)
        text = pytesseract.image_to_string(proc_img, lang=eff_lang)
        pages_out.append({"page": 1, "text": text})

    return {
        "requested_lang": lang,
        "used_lang": eff_lang,
        "available_langs": avail,
        "pages": pages_out,
        "full_text": "\n\n".join(p["text"].strip() for p in pages_out),
    }


def export_ocr_result(
    file_path: Path,
    out_dir: Path,
    output_format: str = "pdf",
    lang: str = "eng",
    enhance: bool = True,
    edited_text: Optional[str] = None,
    dpi: int = 200,
) -> Path:
    fmt = output_format.lower().strip()
    eff_lang = _resolve_lang(lang)

    if fmt == "txt":
        out_txt = out_dir / f"{file_path.stem}_ocr.txt"
        if edited_text is not None:
            out_txt.write_text(edited_text, encoding="utf-8")
        else:
            res = extract_ocr_preview(file_path, lang=eff_lang, enhance=enhance, dpi=dpi)
            out_txt.write_text(res["full_text"], encoding="utf-8")
        return out_txt

    if fmt == "docx":
        out_docx = out_dir / f"{file_path.stem}_ocr.docx"
        doc = DocxDocument()
        if edited_text is not None:
            for block in edited_text.split("\n\n"):
                if block.strip():
                    doc.add_paragraph(block.strip())
        else:
            res = extract_ocr_preview(file_path, lang=eff_lang, enhance=enhance, dpi=dpi)
            for p in res["pages"]:
                if p["page"] > 1:
                    doc.add_page_break()
                doc.add_paragraph(p["text"].strip())
        doc.save(str(out_docx))
        return out_docx

    # Default: searchable PDF
    out_pdf = out_dir / f"{file_path.stem}_searchable.pdf"
    writer = PdfWriter()

    if file_path.suffix.lower() == ".pdf":
        doc = pdfium.PdfDocument(str(file_path))
        scale = dpi / 72.0
        for idx in range(len(doc)):
            pil_img = doc[idx].render(scale=scale).to_pil()
            pdf_bytes = pytesseract.image_to_pdf_or_hocr(pil_img, extension="pdf", lang=eff_lang)
            reader = PdfReader(io.BytesIO(pdf_bytes))
            writer.add_page(reader.pages[0])
        doc.close()
    else:
        pil_img = Image.open(file_path).convert("RGB")
        pdf_bytes = pytesseract.image_to_pdf_or_hocr(pil_img, extension="pdf", lang=eff_lang)
        reader = PdfReader(io.BytesIO(pdf_bytes))
        writer.add_page(reader.pages[0])

    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf
