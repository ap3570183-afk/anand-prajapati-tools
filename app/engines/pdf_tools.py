import base64
import difflib
import io
import json
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import pdfplumber
import pypdfium2 as pdfium
from PIL import Image, ImageChops
from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import ContentStream, NameObject, TextStringObject
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.utils.security import parse_page_ranges, resolve_page_size, run_cmd


def merge_pdfs(pdf_paths: List[Path], out_dir: Path) -> Path:
    writer = PdfWriter()
    for p in pdf_paths:
        reader = PdfReader(str(p))
        for page in reader.pages:
            writer.add_page(page)
    out_pdf = out_dir / "merged.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def split_pdf(
    pdf_path: Path,
    out_dir: Path,
    mode: str = "all",
    page_range: Optional[str] = None,
    every_n: int = 1,
) -> Path:
    reader = PdfReader(str(pdf_path))
    total = len(reader.pages)
    outputs: List[Path] = []

    if mode == "range" and page_range:
        indices = parse_page_ranges(page_range, total)
        writer = PdfWriter()
        for idx in indices:
            writer.add_page(reader.pages[idx])
        out_pdf = out_dir / f"{pdf_path.stem}_split.pdf"
        with open(out_pdf, "wb") as f:
            writer.write(f)
        return out_pdf

    if mode == "every_n":
        n = max(1, int(every_n))
        for start in range(0, total, n):
            writer = PdfWriter()
            end = min(total, start + n)
            for idx in range(start, end):
                writer.add_page(reader.pages[idx])
            out_pdf = out_dir / f"{pdf_path.stem}_part_{start + 1}-{end}.pdf"
            with open(out_pdf, "wb") as f:
                writer.write(f)
            outputs.append(out_pdf)
    else:
        for idx in range(total):
            writer = PdfWriter()
            writer.add_page(reader.pages[idx])
            out_pdf = out_dir / f"{pdf_path.stem}_page_{idx + 1}.pdf"
            with open(out_pdf, "wb") as f:
                writer.write(f)
            outputs.append(out_pdf)

    if len(outputs) == 1:
        return outputs[0]

    zip_path = out_dir / f"{pdf_path.stem}_split.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in outputs:
            zf.write(f, arcname=f.name)
    return zip_path


def compress_pdf(pdf_path: Path, out_dir: Path, preset: str = "ebook") -> Tuple[Path, Dict[str, int]]:
    valid_presets = {"screen", "ebook", "printer", "prepress", "default"}
    p = preset.lower().strip()
    if p not in valid_presets:
        p = "ebook"
    out_pdf = out_dir / f"{pdf_path.stem}_compressed.pdf"
    orig_size = pdf_path.stat().st_size

    res = run_cmd([
        "gs", "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.4",
        f"-dPDFSETTINGS=/{p}", "-dNOPAUSE", "-dQUIET", "-dBATCH",
        f"-sOutputFile={out_pdf}", str(pdf_path),
    ], timeout=120)

    if res.returncode != 0 or not out_pdf.exists():
        # Fallback to pypdf stream compression
        reader = PdfReader(str(pdf_path))
        writer = PdfWriter()
        for page in reader.pages:
            page.compress_content_streams()
            writer.add_page(page)
        with open(out_pdf, "wb") as f:
            writer.write(f)

    new_size = out_pdf.stat().st_size
    return out_pdf, {"original_bytes": orig_size, "compressed_bytes": new_size}


def organise_pdf(pdf_path: Path, out_dir: Path, pages_spec: List[Dict[str, Any]]) -> Path:
    """pages_spec: list of {page_index: 0-based, rotate: 0|90|180|270}."""
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    total = len(reader.pages)

    for item in pages_spec:
        idx = int(item.get("page_index", 0))
        rot = int(item.get("rotate", 0)) % 360
        if 0 <= idx < total:
            page = reader.pages[idx]
            if rot:
                page.rotate(rot)
            writer.add_page(page)

    if len(writer.pages) == 0:
        raise ValueError("At least one page must remain in the PDF.")

    out_pdf = out_dir / f"{pdf_path.stem}_organised.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def rotate_pdf(pdf_path: Path, out_dir: Path, angle: int = 90, page_range: Optional[str] = None) -> Path:
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    indices = set(parse_page_ranges(page_range, len(reader.pages)))
    rot = int(angle) % 360

    for idx, page in enumerate(reader.pages):
        if idx in indices and rot:
            page.rotate(rot)
        writer.add_page(page)

    out_pdf = out_dir / f"{pdf_path.stem}_rotated.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def crop_pdf(
    pdf_path: Path,
    out_dir: Path,
    top_pct: float = 0.0,
    right_pct: float = 0.0,
    bottom_pct: float = 0.0,
    left_pct: float = 0.0,
    page_range: Optional[str] = None,
) -> Path:
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    indices = set(parse_page_ranges(page_range, len(reader.pages)))

    for idx, page in enumerate(reader.pages):
        if idx in indices:
            llx = float(page.mediabox.left)
            lly = float(page.mediabox.bottom)
            urx = float(page.mediabox.right)
            ury = float(page.mediabox.top)
            w = urx - llx
            h = ury - lly
            new_llx = llx + w * (max(0.0, min(45.0, left_pct)) / 100.0)
            new_urx = urx - w * (max(0.0, min(45.0, right_pct)) / 100.0)
            new_lly = lly + h * (max(0.0, min(45.0, bottom_pct)) / 100.0)
            new_ury = ury - h * (max(0.0, min(45.0, top_pct)) / 100.0)
            if new_urx > new_llx + 10 and new_ury > new_lly + 10:
                page.cropbox.lower_left = (new_llx, new_lly)
                page.cropbox.upper_right = (new_urx, new_ury)
                page.mediabox.lower_left = (new_llx, new_lly)
                page.mediabox.upper_right = (new_urx, new_ury)
        writer.add_page(page)

    out_pdf = out_dir / f"{pdf_path.stem}_cropped.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def repair_pdf(pdf_path: Path, out_dir: Path) -> Path:
    out_pdf = out_dir / f"{pdf_path.stem}_repaired.pdf"
    res = run_cmd(["qpdf", "--linearize", str(pdf_path), str(out_pdf)], timeout=60)
    if res.returncode not in (0, 3) or not out_pdf.exists():
        # Ghostscript reconstruction fallback
        res2 = run_cmd([
            "gs", "-o", str(out_pdf), "-sDEVICE=pdfwrite", "-dPDFSETTINGS=/prepress", str(pdf_path)
        ], timeout=90)
        if res2.returncode != 0 or not out_pdf.exists():
            raise RuntimeError(f"PDF repair failed: {res.stderr or res2.stderr}")
    return out_pdf


def extract_pages(pdf_path: Path, out_dir: Path, page_range: str) -> Path:
    return split_pdf(pdf_path, out_dir, mode="range", page_range=page_range)


def extract_images_from_pdf(pdf_path: Path, out_dir: Path) -> Path:
    reader = PdfReader(str(pdf_path))
    extracted: List[Path] = []
    img_idx = 0

    for p_idx, page in enumerate(reader.pages):
        for image_file in page.images:
            img_idx += 1
            ext = Path(image_file.name).suffix or ".png"
            out_img = out_dir / f"page_{p_idx + 1}_img_{img_idx}{ext}"
            with open(out_img, "wb") as f:
                f.write(image_file.data)
            extracted.append(out_img)

    if not extracted:
        raise ValueError("No embedded images found inside this PDF.")
    if len(extracted) == 1:
        return extracted[0]

    zip_path = out_dir / f"{pdf_path.stem}_images.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in extracted:
            zf.write(f, arcname=f.name)
    return zip_path


def extract_text_from_pdf(pdf_path: Path, out_dir: Path) -> Path:
    out_txt = out_dir / f"{pdf_path.stem}_text.txt"
    parts: List[str] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            t = page.extract_text() or ""
            parts.append(f"=== Page {idx} ===\n{t}")
    out_txt.write_text("\n\n".join(parts), encoding="utf-8")
    return out_txt


def add_page_numbers(
    pdf_path: Path,
    out_dir: Path,
    position: str = "bottom-center",
    start_number: int = 1,
    font_size: int = 11,
    fmt: str = "{n} / {total}",
) -> Path:
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    total = len(reader.pages)

    for idx, page in enumerate(reader.pages):
        pw = float(page.mediabox.width)
        ph = float(page.mediabox.height)
        num = start_number + idx
        label = fmt.replace("{n}", str(num)).replace("{total}", str(total + start_number - 1))

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(pw, ph))
        c.setFont("Helvetica", font_size)
        c.setFillColorRGB(0.2, 0.25, 0.35)

        margin_y = 24 if "bottom" in position else ph - 28
        if "left" in position:
            c.drawString(36, margin_y, label)
        elif "right" in position:
            c.drawRightString(pw - 36, margin_y, label)
        else:
            c.drawCentredString(pw / 2.0, margin_y, label)
        c.save()
        buf.seek(0)

        page = writer.add_page(page)
        overlay = PdfReader(buf).pages[0]
        page.merge_page(overlay)

    out_pdf = out_dir / f"{pdf_path.stem}_numbered.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def add_watermark(
    pdf_path: Path,
    out_dir: Path,
    text: str = "CONFIDENTIAL",
    opacity: float = 0.25,
    angle: int = 45,
    font_size: int = 48,
    color_hex: str = "#64748b",
) -> Path:
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    hex_clean = color_hex.lstrip("#")
    r, g, b = (int(hex_clean[i:i + 2], 16) / 255.0 for i in (0, 2, 4)) if len(hex_clean) == 6 else (0.4, 0.45, 0.55)

    for page in reader.pages:
        pw = float(page.mediabox.width)
        ph = float(page.mediabox.height)
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(pw, ph))
        c.saveState()
        c.setFillColorRGB(r, g, b, alpha=max(0.05, min(1.0, opacity)))
        c.setFont("Helvetica-Bold", font_size)
        c.translate(pw / 2.0, ph / 2.0)
        c.rotate(angle)
        c.drawCentredString(0, 0, text)
        c.restoreState()
        c.save()
        buf.seek(0)

        page = writer.add_page(page)
        overlay = PdfReader(buf).pages[0]
        page.merge_page(overlay)

    out_pdf = out_dir / f"{pdf_path.stem}_watermarked.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def remove_watermark(pdf_path: Path, out_dir: Path, target_text: Optional[str] = None) -> Path:
    """Remove matching watermark text operators or watermark annotations from PDF content streams."""
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    needle = (target_text or "").strip().lower()

    for page in reader.pages:
        page = writer.add_page(page)
        # Remove Watermark annotations if present
        if "/Annots" in page:
            annots = page["/Annots"]
            if hasattr(annots, "__iter__"):
                kept = []
                for a in annots:
                    obj = a.get_object()
                    subtype = str(obj.get("/Subtype", ""))
                    if subtype == "/Watermark":
                        continue
                    kept.append(a)
                if kept:
                    page[NameObject("/Annots")] = kept
                else:
                    del page[NameObject("/Annots")]

        # Filter content stream text operators matching target_text
        if needle:
            cs = ContentStream(page.get_contents(), writer)
            new_ops = []
            for operands, operator in cs.operations:
                if operator in (b"Tj", b"TJ") and operands:
                    raw_txt = ""
                    if operator == b"Tj":
                        raw_txt = str(operands[0])
                    else:
                        raw_txt = "".join(str(x) for x in operands[0] if not isinstance(x, (int, float)))
                    if needle in raw_txt.lower():
                        continue
                new_ops.append((operands, operator))
            cs.operations = new_ops
            page.replace_contents(cs)

    out_pdf = out_dir / f"{pdf_path.stem}_cleaned.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def protect_pdf(
    pdf_path: Path,
    out_dir: Path,
    user_password: str,
    owner_password: Optional[str] = None,
) -> Path:
    if not user_password:
        raise ValueError("A password is required to protect the PDF.")
    out_pdf = out_dir / f"{pdf_path.stem}_protected.pdf"
    owner_pw = owner_password or user_password
    res = run_cmd([
        "qpdf", "--encrypt", user_password, owner_pw, "256", "--", str(pdf_path), str(out_pdf)
    ], timeout=60)
    if res.returncode != 0 or not out_pdf.exists():
        reader = PdfReader(str(pdf_path))
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        writer.encrypt(user_password, owner_pw, algorithm="AES-256")
        with open(out_pdf, "wb") as f:
            writer.write(f)
    return out_pdf


def unlock_pdf(pdf_path: Path, out_dir: Path, password: str) -> Path:
    out_pdf = out_dir / f"{pdf_path.stem}_unlocked.pdf"
    res = run_cmd(["qpdf", f"--password={password}", "--decrypt", str(pdf_path), str(out_pdf)], timeout=60)
    if res.returncode != 0 or not out_pdf.exists():
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            ok = reader.decrypt(password)
            if not ok:
                raise ValueError("Incorrect password for this PDF.")
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        with open(out_pdf, "wb") as f:
            writer.write(f)
    return out_pdf


def flatten_pdf(pdf_path: Path, out_dir: Path) -> Path:
    out_pdf = out_dir / f"{pdf_path.stem}_flattened.pdf"
    res = run_cmd([
        "gs", "-sDEVICE=pdfwrite", "-dNOPAUSE", "-dQUIET", "-dBATCH",
        "-dPreserveAnnots=false", f"-sOutputFile={out_pdf}", str(pdf_path)
    ], timeout=90)
    if res.returncode != 0 or not out_pdf.exists():
        raise RuntimeError(f"Flatten failed: {res.stderr}")
    return out_pdf


def create_pdf_form(pdf_path: Path, out_dir: Path, fields: List[Dict[str, Any]]) -> Path:
    """Create interactive AcroForm fields on an existing PDF."""
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    total = len(reader.pages)

    fields_by_page: Dict[int, List[Dict[str, Any]]] = {}
    for f in fields:
        p = max(0, min(total - 1, int(f.get("page", 1)) - 1))
        fields_by_page.setdefault(p, []).append(f)

    for idx, page in enumerate(reader.pages):
        pw = float(page.mediabox.width)
        ph = float(page.mediabox.height)
        page_fields = fields_by_page.get(idx, [])
        if page_fields:
            buf = io.BytesIO()
            c = canvas.Canvas(buf, pagesize=(pw, ph))
            form = c.acroForm
            for i, fld in enumerate(page_fields):
                name = str(fld.get("name") or f"field_{idx + 1}_{i + 1}")
                ftype = str(fld.get("type", "text")).lower()
                x = float(fld.get("x", 72))
                # Convert top-down UI Y if needed, or accept PDF bottom-up Y
                y = float(fld.get("y", ph - 120))
                w = float(fld.get("width", 180))
                h = float(fld.get("height", 24))
                label = str(fld.get("label", ""))
                if label:
                    c.setFont("Helvetica", 10)
                    c.drawString(x, y + h + 4, label)
                if ftype == "checkbox":
                    form.checkbox(
                        name=name,
                        x=x, y=y, size=min(w, h, 20),
                        borderColor=colors.HexColor("#334155"),
                        fillColor=colors.white,
                        checked=bool(fld.get("checked", False)),
                    )
                else:
                    form.textfield(
                        name=name,
                        x=x, y=y, width=w, height=h,
                        borderColor=colors.HexColor("#475569"),
                        fillColor=colors.HexColor("#f8fafc"),
                        textColor=colors.black,
                        fontSize=11,
                        value=str(fld.get("default", "")),
                    )
            c.showPage()
            c.save()
            buf.seek(0)
            page = writer.add_page(page)
            ov_reader = PdfReader(buf)
            overlay = ov_reader.pages[0]
            page.merge_page(overlay)
            if "/Annots" in overlay:
                existing = page.get("/Annots") or []
                for a in overlay["/Annots"]:
                    existing.append(a)
                page[NameObject("/Annots")] = existing
            if "/AcroForm" in ov_reader.trailer["/Root"]:
                writer._root_object[NameObject("/AcroForm")] = ov_reader.trailer["/Root"]["/AcroForm"]
        else:
            writer.add_page(page)

    out_pdf = out_dir / f"{pdf_path.stem}_form.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def inspect_form_fields(pdf_path: Path) -> List[Dict[str, Any]]:
    reader = PdfReader(str(pdf_path))
    fields = reader.get_fields() or {}
    out = []
    for name, info in fields.items():
        out.append({
            "name": name,
            "type": str(info.get("/FT", "/Tx")),
            "value": str(info.get("/V", "")),
        })
    return out


def fill_pdf_form(pdf_path: Path, out_dir: Path, values: Dict[str, Any]) -> Path:
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    writer.append(reader)
    for page in writer.pages:
        writer.update_page_form_field_values(page, values)
    out_pdf = out_dir / f"{pdf_path.stem}_filled.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def sign_pdf(
    pdf_path: Path,
    out_dir: Path,
    signature_data_url: str,
    page_num: int = 1,
    x_pct: float = 60.0,
    y_pct: float = 80.0,
    width_pct: float = 25.0,
    signer_name: Optional[str] = None,
) -> Path:
    if "," in signature_data_url:
        _, b64 = signature_data_url.split(",", 1)
    else:
        b64 = signature_data_url
    sig_bytes = base64.b64decode(b64)
    sig_img = Image.open(io.BytesIO(sig_bytes)).convert("RGBA")

    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    target_idx = max(0, min(len(reader.pages) - 1, page_num - 1))

    for idx, page in enumerate(reader.pages):
        if idx == target_idx:
            pw = float(page.mediabox.width)
            ph = float(page.mediabox.height)
            draw_w = pw * (max(5.0, min(80.0, width_pct)) / 100.0)
            draw_h = draw_w * (sig_img.height / max(1, sig_img.width))
            draw_x = pw * (max(0.0, min(95.0, x_pct)) / 100.0)
            # y_pct from top
            draw_y = ph - (ph * (max(0.0, min(95.0, y_pct)) / 100.0)) - draw_h

            buf = io.BytesIO()
            c = canvas.Canvas(buf, pagesize=(pw, ph))
            sig_buf = io.BytesIO()
            sig_img.save(sig_buf, format="PNG")
            sig_buf.seek(0)
            c.drawImage(ImageReader(sig_buf), draw_x, max(10, draw_y), width=draw_w, height=draw_h, mask="auto")
            if signer_name:
                c.setFont("Helvetica", 9)
                c.drawString(draw_x, max(2, draw_y - 11), f"Signed by: {signer_name}")
            c.save()
            buf.seek(0)
            page = writer.add_page(page)
            page.merge_page(PdfReader(buf).pages[0])
        else:
            writer.add_page(page)

    out_pdf = out_dir / f"{pdf_path.stem}_signed.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def redact_pdf(
    pdf_path: Path,
    out_dir: Path,
    keywords: Optional[List[str]] = None,
    boxes: Optional[List[Dict[str, Any]]] = None,
    permanent_rasterize: bool = True,
) -> Path:
    """Permanently redact keywords or percentage-based boxes on PDF pages."""
    keywords = [k.strip() for k in (keywords or []) if k.strip()]
    boxes = boxes or []

    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()

    # Locate keyword bounding boxes via pdfplumber
    auto_boxes: Dict[int, List[Tuple[float, float, float, float]]] = {}
    if keywords:
        with pdfplumber.open(str(pdf_path)) as pdf:
            for p_idx, page in enumerate(pdf.pages):
                words = page.extract_words() or []
                ph = float(page.height)
                for w in words:
                    wt = w.get("text", "")
                    if any(kw.lower() in wt.lower() for kw in keywords):
                        x0 = float(w["x0"]) - 2
                        x1 = float(w["x1"]) + 2
                        y0 = ph - float(w["bottom"]) - 2
                        y1 = ph - float(w["top"]) + 2
                        auto_boxes.setdefault(p_idx, []).append((x0, y0, x1 - x0, y1 - y0))

    # Strip matching text operators from content streams
    for p_idx, page in enumerate(reader.pages):
        page = writer.add_page(page)
        pw = float(page.mediabox.width)
        ph = float(page.mediabox.height)

        if keywords:
            cs = ContentStream(page.get_contents(), writer)
            new_ops = []
            for operands, operator in cs.operations:
                if operator in (b"Tj", b"TJ") and operands:
                    raw = str(operands[0]) if operator == b"Tj" else "".join(
                        str(x) for x in operands[0] if not isinstance(x, (int, float))
                    )
                    if any(kw.lower() in raw.lower() for kw in keywords):
                        continue
                new_ops.append((operands, operator))
            cs.operations = new_ops
            page.replace_contents(cs)

        rects = list(auto_boxes.get(p_idx, []))
        for b in boxes:
            if int(b.get("page", 1)) - 1 == p_idx:
                bx = pw * (float(b.get("x_pct", 0)) / 100.0)
                bw = pw * (float(b.get("w_pct", 10)) / 100.0)
                bh = ph * (float(b.get("h_pct", 5)) / 100.0)
                by = ph - (ph * (float(b.get("y_pct", 0)) / 100.0)) - bh
                rects.append((bx, by, bw, bh))

        if rects:
            buf = io.BytesIO()
            c = canvas.Canvas(buf, pagesize=(pw, ph))
            c.setFillColorRGB(0, 0, 0)
            for rx, ry, rw, rh in rects:
                c.rect(rx, ry, rw, rh, fill=1, stroke=0)
            c.save()
            buf.seek(0)
            page.merge_page(PdfReader(buf).pages[0])

    interim_pdf = out_dir / f"{pdf_path.stem}_redacted_vec.pdf"
    with open(interim_pdf, "wb") as f:
        writer.write(f)

    if not permanent_rasterize:
        return interim_pdf

    # Rasterize + rebuild PDF so redacted underlying vectors cannot be recovered
    doc = pdfium.PdfDocument(str(interim_pdf))
    out_pdf = out_dir / f"{pdf_path.stem}_redacted.pdf"
    c = canvas.Canvas(str(out_pdf))
    for idx in range(len(doc)):
        pil_img = doc[idx].render(scale=180 / 72.0).to_pil().convert("RGB")
        pw_pt = pil_img.width * 72.0 / 180.0
        ph_pt = pil_img.height * 72.0 / 180.0
        c.setPageSize((pw_pt, ph_pt))
        img_buf = io.BytesIO()
        pil_img.save(img_buf, format="JPEG", quality=92)
        img_buf.seek(0)
        c.drawImage(ImageReader(img_buf), 0, 0, width=pw_pt, height=ph_pt)
        c.showPage()
    c.save()
    doc.close()
    return out_pdf


def compare_pdfs(pdf_a: Path, pdf_b: Path, out_dir: Path) -> Tuple[Path, Dict[str, Any]]:
    with pdfplumber.open(str(pdf_a)) as pa, pdfplumber.open(str(pdf_b)) as pb:
        text_a = [p.extract_text() or "" for p in pa.pages]
        text_b = [p.extract_text() or "" for p in pb.pages]

    diff_lines = list(difflib.unified_diff(
        "\n".join(text_a).splitlines(),
        "\n".join(text_b).splitlines(),
        fromfile=pdf_a.name,
        tofile=pdf_b.name,
        lineterm="",
    ))

    doc_a = pdfium.PdfDocument(str(pdf_a))
    doc_b = pdfium.PdfDocument(str(pdf_b))
    max_pages = max(len(doc_a), len(doc_b))
    diff_images: List[Path] = []
    changed_pages = []

    for idx in range(max_pages):
        img_a = doc_a[idx].render(scale=1.5).to_pil().convert("RGB") if idx < len(doc_a) else None
        img_b = doc_b[idx].render(scale=1.5).to_pil().convert("RGB") if idx < len(doc_b) else None
        if img_a and img_b:
            if img_a.size != img_b.size:
                img_b = img_b.resize(img_a.size)
            diff = ImageChops.difference(img_a, img_b)
            if diff.getbbox() is not None:
                changed_pages.append(idx + 1)
                # Highlight differences in red over side-by-side
                arr_b = np.array(img_b)
                arr_diff = np.array(diff.convert("L"))
                mask = arr_diff > 15
                arr_b[mask] = [239, 68, 68]
                out_img = out_dir / f"diff_page_{idx + 1}.png"
                Image.fromarray(arr_b).save(out_img)
                diff_images.append(out_img)
        else:
            changed_pages.append(idx + 1)

    doc_a.close()
    doc_b.close()

    report_txt = out_dir / "comparison_report.txt"
    report_txt.write_text(
        f"Comparison: {pdf_a.name} vs {pdf_b.name}\n"
        f"Changed Pages: {changed_pages or 'None (visually identical)'}\n\n"
        + ("\n".join(diff_lines) if diff_lines else "No text differences detected."),
        encoding="utf-8",
    )

    zip_path = out_dir / "pdf_comparison.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(report_txt, arcname=report_txt.name)
        for d in diff_images:
            zf.write(d, arcname=d.name)

    return zip_path, {
        "pages_a": len(text_a),
        "pages_b": len(text_b),
        "changed_pages": changed_pages,
        "diff_preview": diff_lines[:60],
    }


def convert_to_pdfa(pdf_path: Path, out_dir: Path) -> Path:
    out_pdf = out_dir / f"{pdf_path.stem}_pdfa.pdf"
    res = run_cmd([
        "gs", "-dPDFA=2", "-dBATCH", "-dNOPAUSE", "-dNOOUTERSAVE",
        "-sProcessColorModel=DeviceRGB", "-sDEVICE=pdfwrite",
        "-dPDFACompatibilityPolicy=1", f"-sOutputFile={out_pdf}", str(pdf_path),
    ], timeout=120)
    if res.returncode != 0 or not out_pdf.exists():
        raise RuntimeError(f"PDF/A conversion failed: {res.stderr}")
    return out_pdf


def inspect_metadata(pdf_path: Path) -> Dict[str, str]:
    reader = PdfReader(str(pdf_path))
    meta = reader.metadata or {}
    return {
        "title": str(meta.get("/Title", "")),
        "author": str(meta.get("/Author", "")),
        "subject": str(meta.get("/Subject", "")),
        "keywords": str(meta.get("/Keywords", "")),
        "creator": str(meta.get("/Creator", "")),
        "producer": str(meta.get("/Producer", "")),
        "pages": str(len(reader.pages)),
    }


def edit_metadata(pdf_path: Path, out_dir: Path, meta: Dict[str, str]) -> Path:
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    writer.append(reader)
    mapping = {}
    for k, pdf_k in [
        ("title", "/Title"),
        ("author", "/Author"),
        ("subject", "/Subject"),
        ("keywords", "/Keywords"),
        ("creator", "/Creator"),
    ]:
        if k in meta and meta[k] is not None:
            mapping[pdf_k] = str(meta[k])
    writer.add_metadata(mapping)
    out_pdf = out_dir / f"{pdf_path.stem}_metadata.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def resize_pdf_pages(
    pdf_path: Path,
    out_dir: Path,
    page_size: str = "a4",
    orientation: str = "portrait",
    custom_w_mm: Optional[float] = None,
    custom_h_mm: Optional[float] = None,
) -> Path:
    target = resolve_page_size(page_size, orientation, custom_w_mm, custom_h_mm)
    if target is None:
        return pdf_path
    tw, th = target
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()

    for page in reader.pages:
        pw = float(page.mediabox.width)
        ph = float(page.mediabox.height)
        scale = min(tw / pw, th / ph)
        tx = (tw - pw * scale) / 2.0
        ty = (th - ph * scale) / 2.0

        new_page = writer.add_blank_page(width=tw, height=th)
        new_page.merge_transformed_page(
            page,
            Transformation().scale(scale, scale).translate(tx, ty),
        )

    out_pdf = out_dir / f"{pdf_path.stem}_resized.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf
