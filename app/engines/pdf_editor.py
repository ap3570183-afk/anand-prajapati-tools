import base64
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import pdfplumber
import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ContentStream, NameObject, TextStringObject
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.utils.security import resolve_page_size


def _pil_to_data_url(img: Image.Image, fmt: str = "PNG") -> str:
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    mime = "image/png" if fmt.upper() == "PNG" else "image/jpeg"
    return f"data:{mime};base64,{b64}"


def inspect_pdf_for_editor(pdf_path: Path, preview_dpi: int = 120) -> Dict[str, Any]:
    reader = PdfReader(str(pdf_path))
    pdfium_doc = pdfium.PdfDocument(str(pdf_path))
    pages_data: List[Dict[str, Any]] = []
    total_chars = 0

    with pdfplumber.open(str(pdf_path)) as plum_pdf:
        for idx, page in enumerate(reader.pages):
            pw = float(page.mediabox.width)
            ph = float(page.mediabox.height)

            # Render page preview & thumbnail
            scale = preview_dpi / 72.0
            pil_preview = pdfium_doc[idx].render(scale=scale).to_pil().convert("RGB")
            thumb = pil_preview.copy()
            thumb.thumbnail((180, 260))

            # Extract text lines/blocks with coordinates
            p_plum = plum_pdf.pages[idx]
            words = p_plum.extract_words(extra_attrs=["fontname", "size"]) or []
            # Group words into line-level editable text items
            lines: List[Dict[str, Any]] = []
            current_line: List[Dict[str, Any]] = []
            for w in sorted(words, key=lambda x: (round(x["top"], 1), x["x0"])):
                if not current_line:
                    current_line.append(w)
                else:
                    prev = current_line[-1]
                    if abs(w["top"] - prev["top"]) <= 4.0 and (w["x0"] - prev["x1"]) < 25.0:
                        current_line.append(w)
                    else:
                        lines.append(_merge_words_to_line(current_line, idx + 1))
                        current_line = [w]
            if current_line:
                lines.append(_merge_words_to_line(current_line, idx + 1))

            for ln in lines:
                total_chars += len(ln["text"])

            # Extract embedded images metadata
            images_meta: List[Dict[str, Any]] = []
            for img_idx, im in enumerate(page.images):
                try:
                    pil_im = Image.open(io.BytesIO(im.data))
                    images_meta.append({
                        "id": f"img_{idx + 1}_{img_idx + 1}",
                        "name": im.name,
                        "width": pil_im.width,
                        "height": pil_im.height,
                        "data_url": _pil_to_data_url(pil_im.convert("RGBA"), "PNG"),
                    })
                except Exception:
                    pass

            pages_data.append({
                "page_number": idx + 1,
                "width_pt": round(pw, 2),
                "height_pt": round(ph, 2),
                "rotation": int(page.get("/Rotate", 0) or 0),
                "preview_url": _pil_to_data_url(pil_preview, "JPEG"),
                "thumbnail_url": _pil_to_data_url(thumb, "JPEG"),
                "text_elements": lines,
                "images": images_meta,
            })

    pdfium_doc.close()
    return {
        "filename": pdf_path.name,
        "page_count": len(pages_data),
        "is_encrypted": reader.is_encrypted,
        "is_scanned": total_chars == 0,
        "pages": pages_data,
    }


def _merge_words_to_line(words: List[Dict[str, Any]], page_num: int) -> Dict[str, Any]:
    text = " ".join(w["text"] for w in words)
    x0 = min(float(w["x0"]) for w in words)
    top = min(float(w["top"]) for w in words)
    x1 = max(float(w["x1"]) for w in words)
    bottom = max(float(w["bottom"]) for w in words)
    fontname = str(words[0].get("fontname", "Helvetica"))
    size = float(words[0].get("size", 11.0))
    return {
        "id": f"txt_{page_num}_{round(x0)}_{round(top)}",
        "text": text,
        "x": round(x0, 2),
        "y": round(top, 2),
        "width": round(max(10.0, x1 - x0), 2),
        "height": round(max(8.0, bottom - top), 2),
        "font_family": fontname,
        "font_size": round(size, 1),
        "color": "#0f172a",
    }


def _map_font_name(family: str, bold: bool = False, italic: bool = False) -> str:
    fam = (family or "Helvetica").lower()
    if "times" in fam or "serif" in fam:
        if bold and italic:
            return "Times-BoldItalic"
        if bold:
            return "Times-Bold"
        if italic:
            return "Times-Italic"
        return "Times-Roman"
    if "courier" in fam or "mono" in fam:
        if bold and italic:
            return "Courier-BoldOblique"
        if bold:
            return "Courier-Bold"
        if italic:
            return "Courier-Oblique"
        return "Courier"
    if bold and italic:
        return "Helvetica-BoldOblique"
    if bold:
        return "Helvetica-Bold"
    if italic:
        return "Helvetica-Oblique"
    return "Helvetica"


def _hex_to_rgb(color_hex: str):
    c = (color_hex or "#000000").lstrip("#")
    if len(c) == 6:
        return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return (0.0, 0.0, 0.0)


def _content_stream_find_replace(page, reader: PdfReader, replacements: List[Dict[str, str]]) -> None:
    if not replacements:
        return
    cs = ContentStream(page.get_contents(), reader)
    new_ops = []
    for operands, operator in cs.operations:
        if operator == b"Tj" and operands:
            val = str(operands[0])
            for rep in replacements:
                find_s = rep.get("find", "")
                repl_s = rep.get("replace", "")
                if find_s and find_s in val:
                    val = val.replace(find_s, repl_s)
            operands = [TextStringObject(val)]
        elif operator == b"TJ" and operands and isinstance(operands[0], list):
            joined = "".join(str(x) for x in operands[0] if not isinstance(x, (int, float)))
            replaced = joined
            did_change = False
            for rep in replacements:
                find_s = rep.get("find", "")
                repl_s = rep.get("replace", "")
                if find_s and find_s in replaced:
                    replaced = replaced.replace(find_s, repl_s)
                    did_change = True
            if did_change:
                operands = [[TextStringObject(replaced)]]
        new_ops.append((operands, operator))
    cs.operations = new_ops
    page.replace_contents(cs)


def apply_editor_changes(
    pdf_path: Path,
    out_dir: Path,
    spec: Dict[str, Any],
    insert_pdf_paths: Optional[Dict[str, Path]] = None,
) -> Path:
    """
    Apply full content-stream, object-level, and page-level edits to a PDF.
    spec schema:
      - find_replace: [{find, replace}]
      - pages: [{
          source_page_index: int (0-based, or -1 for blank),
          insert_pdf_key?: str,
          insert_page_index?: int,
          rotate?: int,
          width_pt?: float,
          height_pt?: float,
          cover_boxes?: [{x, y, width, height, fill?: "#ffffff"}],
          elements?: [{
             type: "text" | "image" | "rect" | "circle" | "line" | "arrow",
             ...
          }]
        }]
    """
    reader = PdfReader(str(pdf_path))
    insert_readers: Dict[str, PdfReader] = {}
    for k, p in (insert_pdf_paths or {}).items():
        insert_readers[k] = PdfReader(str(p))

    find_replace = spec.get("find_replace", [])
    pages_spec = spec.get("pages")
    if not pages_spec:
        pages_spec = [{"source_page_index": i} for i in range(len(reader.pages))]

    writer = PdfWriter()

    for p_spec in pages_spec:
        src_idx = int(p_spec.get("source_page_index", 0))
        insert_key = p_spec.get("insert_pdf_key")

        if insert_key and insert_key in insert_readers:
            ins_idx = int(p_spec.get("insert_page_index", 0))
            page = insert_readers[insert_key].pages[ins_idx]
        elif src_idx < 0:
            pw = float(p_spec.get("width_pt", 595.28))
            ph = float(p_spec.get("height_pt", 841.89))
            page = writer.add_blank_page(width=pw, height=ph)
            # We will merge overlay directly onto this blank page
            _apply_page_overlay(page, p_spec, pw, ph)
            continue
        else:
            if src_idx >= len(reader.pages):
                continue
            page = reader.pages[src_idx]

        page = writer.add_page(page)
        if find_replace:
            _content_stream_find_replace(page, writer, find_replace)

        rot = int(p_spec.get("rotate", 0)) % 360
        if rot:
            page.rotate(rot)

        pw = float(page.mediabox.width)
        ph = float(page.mediabox.height)
        _apply_page_overlay(page, p_spec, pw, ph)

    out_pdf = out_dir / f"{pdf_path.stem}_edited.pdf"
    with open(out_pdf, "wb") as f:
        writer.write(f)
    return out_pdf


def _apply_page_overlay(page, p_spec: Dict[str, Any], pw: float, ph: float) -> None:
    cover_boxes = p_spec.get("cover_boxes", [])
    elements = p_spec.get("elements", [])
    if not cover_boxes and not elements:
        return

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(pw, ph))

    # 1. Cover/delete original text or image regions cleanly
    for box in cover_boxes:
        r, g, b = _hex_to_rgb(box.get("fill", "#ffffff"))
        c.setFillColorRGB(r, g, b)
        bx = float(box.get("x", 0))
        bw = float(box.get("width", 50))
        bh = float(box.get("height", 16))
        by = ph - float(box.get("y", 0)) - bh
        c.rect(bx - 1, by - 1, bw + 2, bh + 2, fill=1, stroke=0)

    # 2. Draw added/modified elements in z-order
    for el in elements:
        etype = el.get("type", "text")
        opacity = float(el.get("opacity", 1.0))

        if etype == "text":
            c.saveState()
            font_name = _map_font_name(
                el.get("font_family", "Helvetica"),
                bool(el.get("bold", False)),
                bool(el.get("italic", False)),
            )
            font_size = float(el.get("font_size", 12))
            r, g, b = _hex_to_rgb(el.get("color", "#0f172a"))
            c.setFillColorRGB(r, g, b, alpha=opacity)
            c.setFont(font_name, font_size)

            x = float(el.get("x", 50))
            y_top = float(el.get("y", 50))
            line_height = float(el.get("line_height", 1.25)) * font_size
            align = el.get("align", "left")
            box_w = float(el.get("width", 200))
            text_str = str(el.get("text", ""))
            lines = text_str.splitlines() or [""]

            for li, line in enumerate(lines):
                baseline_y = ph - y_top - font_size - (li * line_height)
                if align == "center":
                    c.drawCentredString(x + box_w / 2.0, baseline_y, line)
                elif align == "right":
                    c.drawRightString(x + box_w, baseline_y, line)
                else:
                    c.drawString(x, baseline_y, line)

                if el.get("underline"):
                    tw = c.stringWidth(line, font_name, font_size)
                    ux = x if align == "left" else (x + (box_w - tw) / 2.0 if align == "center" else x + box_w - tw)
                    c.setStrokeColorRGB(r, g, b, alpha=opacity)
                    c.setLineWidth(max(0.7, font_size * 0.07))
                    c.line(ux, baseline_y - 2, ux + tw, baseline_y - 2)

            if el.get("link"):
                link_y = ph - y_top - (len(lines) * line_height)
                c.linkURL(str(el["link"]), (x, link_y, x + box_w, ph - y_top), relative=0)
            c.restoreState()

        elif etype == "image" and el.get("data_url"):
            try:
                data_url = str(el["data_url"])
                b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
                pil_im = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGBA")
                if opacity < 1.0:
                    alpha = pil_im.split()[3].point(lambda p: int(p * opacity))
                    pil_im.putalpha(alpha)
                rot_deg = float(el.get("angle", 0))
                if rot_deg:
                    pil_im = pil_im.rotate(-rot_deg, expand=True)

                im_buf = io.BytesIO()
                pil_im.save(im_buf, format="PNG")
                im_buf.seek(0)

                x = float(el.get("x", 50))
                w = float(el.get("width", 120))
                h = float(el.get("height", 120))
                y = ph - float(el.get("y", 50)) - h
                c.drawImage(ImageReader(im_buf), x, y, width=w, height=h, mask="auto")
            except Exception:
                pass

        elif etype == "rect":
            c.saveState()
            x = float(el.get("x", 50))
            w = float(el.get("width", 100))
            h = float(el.get("height", 60))
            y = ph - float(el.get("y", 50)) - h
            fill_hex = el.get("fill")
            stroke_hex = el.get("stroke", "#2563eb")
            sw = float(el.get("stroke_width", 2))
            has_fill = 1 if (fill_hex and fill_hex != "transparent") else 0
            if has_fill:
                fr, fg, fb = _hex_to_rgb(fill_hex)
                c.setFillColorRGB(fr, fg, fb, alpha=opacity)
            sr, sg, sb = _hex_to_rgb(stroke_hex)
            c.setStrokeColorRGB(sr, sg, sb, alpha=opacity)
            c.setLineWidth(sw)
            c.rect(x, y, w, h, fill=has_fill, stroke=1 if sw > 0 else 0)
            c.restoreState()

        elif etype == "circle":
            c.saveState()
            x = float(el.get("x", 50))
            w = float(el.get("width", 80))
            h = float(el.get("height", 80))
            y = ph - float(el.get("y", 50)) - h
            fill_hex = el.get("fill")
            stroke_hex = el.get("stroke", "#2563eb")
            sw = float(el.get("stroke_width", 2))
            has_fill = 1 if (fill_hex and fill_hex != "transparent") else 0
            if has_fill:
                fr, fg, fb = _hex_to_rgb(fill_hex)
                c.setFillColorRGB(fr, fg, fb, alpha=opacity)
            sr, sg, sb = _hex_to_rgb(stroke_hex)
            c.setStrokeColorRGB(sr, sg, sb, alpha=opacity)
            c.setLineWidth(sw)
            c.ellipse(x, y, x + w, y + h, fill=has_fill, stroke=1 if sw > 0 else 0)
            c.restoreState()

        elif etype in ("line", "arrow"):
            c.saveState()
            x1 = float(el.get("x1", el.get("x", 50)))
            y1 = ph - float(el.get("y1", el.get("y", 50)))
            x2 = float(el.get("x2", x1 + 100))
            y2 = ph - float(el.get("y2", float(el.get("y", 50))))
            sr, sg, sb = _hex_to_rgb(el.get("stroke", "#2563eb"))
            sw = float(el.get("stroke_width", 2))
            c.setStrokeColorRGB(sr, sg, sb, alpha=opacity)
            c.setLineWidth(sw)
            c.line(x1, y1, x2, y2)
            if etype == "arrow":
                import math
                ang = math.atan2(y2 - y1, x2 - x1)
                head_len = max(8.0, sw * 4.0)
                c.line(x2, y2, x2 - head_len * math.cos(ang - 0.45), y2 - head_len * math.sin(ang - 0.45))
                c.line(x2, y2, x2 - head_len * math.cos(ang + 0.45), y2 - head_len * math.sin(ang + 0.45))
            c.restoreState()

    c.save()
    buf.seek(0)
    overlay_page = PdfReader(buf).pages[0]
    page.merge_page(overlay_page)
