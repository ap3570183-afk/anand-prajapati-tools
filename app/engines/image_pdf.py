import io
import json
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

import pypdfium2 as pdfium
from PIL import Image, ImageOps
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.utils.security import parse_page_ranges, resolve_page_size, run_cmd


def _load_image_with_fallback(path: Path) -> Image.Image:
    """Load an image using Pillow, with ffmpeg/SVG fallback for exotic formats."""
    ext = path.suffix.lower()
    if ext == ".svg":
        # Try cairosvg if installed in production/Docker
        try:
            import cairosvg
            png_bytes = cairosvg.svg2png(url=str(path), scale=2.0)
            return Image.open(io.BytesIO(png_bytes))
        except ImportError:
            pass
        # Fallback: render basic SVG or convert via libreoffice/ffmpeg
        tmp_png = path.with_suffix(".converted.png")
        res = run_cmd(["ffmpeg", "-y", "-i", str(path), str(tmp_png)], timeout=30)
        if res.returncode == 0 and tmp_png.exists():
            return Image.open(tmp_png)
        # Render minimal SVG bounding box via PIL if simple
        raise RuntimeError("SVG rasterization requires cairosvg or ImageMagick in this environment.")

    try:
        img = Image.open(path)
        img = ImageOps.exif_transpose(img)
        img.load()
        return img
    except Exception:
        # Fallback to ffmpeg (handles AVIF, HEIC, JP2, etc. when compiled in)
        tmp_png = path.with_suffix(".fallback.png")
        res = run_cmd(["ffmpeg", "-y", "-i", str(path), str(tmp_png)], timeout=30)
        if res.returncode == 0 and tmp_png.exists():
            return Image.open(tmp_png)
        raise


def _apply_image_transforms(
    img: Image.Image,
    rotate_deg: int = 0,
    crop_pct: Optional[Dict[str, float]] = None,
) -> Image.Image:
    if crop_pct:
        w, h = img.size
        left = max(0, min(w - 1, int(w * (crop_pct.get("x", 0) / 100.0))))
        top = max(0, min(h - 1, int(h * (crop_pct.get("y", 0) / 100.0))))
        cw = max(1, int(w * (crop_pct.get("w", 100) / 100.0)))
        ch = max(1, int(h * (crop_pct.get("h", 100) / 100.0)))
        right = min(w, left + cw)
        bottom = min(h, top + ch)
        if right > left and bottom > top:
            img = img.crop((left, top, right, bottom))

    if rotate_deg and rotate_deg % 360 != 0:
        # PIL rotates counter-clockwise; negate for clockwise UI convention
        img = img.rotate(-rotate_deg, expand=True)
    return img


def _render_single_image_page(
    c: canvas.Canvas,
    img: Image.Image,
    page_size: str,
    orientation: str,
    margin_pt: float,
    quality: int,
    custom_w_mm: Optional[float],
    custom_h_mm: Optional[float],
) -> None:
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        if img.mode == "P":
            img = img.convert("RGBA")
        if img.mode in ("RGBA", "LA"):
            bg.paste(img, mask=img.split()[-1])
            img = bg
        else:
            img = img.convert("RGB")
    elif img.mode != "RGB":
        img = img.convert("RGB")

    iw, ih = img.size
    resolved = resolve_page_size(page_size, orientation, custom_w_mm, custom_h_mm)
    if resolved is None:
        # Original image size (1 px = 0.75 pt at 96 DPI, or 72 DPI = 1 pt)
        pw, ph = float(iw), float(ih)
        eff_margin = min(margin_pt, pw * 0.2, ph * 0.2)
    else:
        pw, ph = resolved
        eff_margin = margin_pt

    c.setPageSize((pw, ph))
    avail_w = max(10.0, pw - 2 * eff_margin)
    avail_h = max(10.0, ph - 2 * eff_margin)

    scale = min(avail_w / iw, avail_h / ih)
    draw_w = iw * scale
    draw_h = ih * scale
    x = (pw - draw_w) / 2.0
    y = (ph - draw_h) / 2.0

    buf = io.BytesIO()
    q = max(10, min(100, int(quality)))
    img.save(buf, format="JPEG", quality=q, optimize=True)
    buf.seek(0)

    c.drawImage(ImageReader(buf), x, y, width=draw_w, height=draw_h)
    c.showPage()


def images_to_pdf(
    image_paths: List[Path],
    out_dir: Path,
    page_size: str = "a4",
    orientation: str = "portrait",
    margin_mm: float = 10.0,
    quality: int = 85,
    mode: str = "merge",
    transforms_json: Optional[str] = None,
    custom_width_mm: Optional[float] = None,
    custom_height_mm: Optional[float] = None,
) -> Path:
    transforms = []
    if transforms_json:
        try:
            transforms = json.loads(transforms_json)
        except Exception:
            transforms = []

    margin_pt = max(0.0, float(margin_mm)) * 72.0 / 25.4

    if mode == "separate" and len(image_paths) > 1:
        zip_path = out_dir / "images_to_pdf.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for idx, img_path in enumerate(image_paths):
                img = _load_image_with_fallback(img_path)
                t = transforms[idx] if idx < len(transforms) else {}
                img = _apply_image_transforms(
                    img,
                    rotate_deg=int(t.get("rotate", 0)),
                    crop_pct=t.get("crop"),
                )
                pdf_path = out_dir / f"{idx + 1:02d}_{img_path.stem}.pdf"
                c = canvas.Canvas(str(pdf_path))
                _render_single_image_page(
                    c, img, page_size, orientation, margin_pt, quality, custom_width_mm, custom_height_mm
                )
                c.save()
                zf.write(pdf_path, arcname=pdf_path.name)
        return zip_path

    # Single merged PDF (or single image -> single PDF)
    out_name = f"{image_paths[0].stem}.pdf" if len(image_paths) == 1 else "merged_images.pdf"
    pdf_path = out_dir / out_name
    c = canvas.Canvas(str(pdf_path))
    for idx, img_path in enumerate(image_paths):
        img = _load_image_with_fallback(img_path)
        t = transforms[idx] if idx < len(transforms) else {}
        img = _apply_image_transforms(
            img,
            rotate_deg=int(t.get("rotate", 0)),
            crop_pct=t.get("crop"),
        )
        _render_single_image_page(
            c, img, page_size, orientation, margin_pt, quality, custom_width_mm, custom_height_mm
        )
    c.save()
    return pdf_path


def pdf_to_images(
    pdf_paths: List[Path],
    out_dir: Path,
    output_format: str = "png",
    dpi: int = 150,
    quality: int = 90,
    page_range: Optional[str] = None,
    transparent_bg: bool = False,
) -> Tuple[Path, List[Path]]:
    fmt = output_format.lower().strip()
    if fmt == "jpg":
        fmt = "jpeg"
    dpi = max(36, min(600, int(dpi)))
    quality = max(10, min(100, int(quality)))
    scale = dpi / 72.0

    generated_files: List[Path] = []

    for pdf_path in pdf_paths:
        if fmt == "svg":
            # Vector SVG export via pdftocairo
            doc = pdfium.PdfDocument(str(pdf_path))
            total_pages = len(doc)
            doc.close()
            indices = parse_page_ranges(page_range, total_pages)
            for idx in indices:
                pno = idx + 1
                out_svg = out_dir / f"{pdf_path.stem}_page_{pno}.svg"
                res = run_cmd(
                    ["pdftocairo", "-svg", "-f", str(pno), "-l", str(pno), str(pdf_path), str(out_svg)],
                    timeout=60,
                )
                if res.returncode == 0 and out_svg.exists():
                    generated_files.append(out_svg)
            continue

        doc = pdfium.PdfDocument(str(pdf_path))
        total_pages = len(doc)
        indices = parse_page_ranges(page_range, total_pages)

        for idx in indices:
            page = doc[idx]
            bitmap = page.render(
                scale=scale,
                fill_color=(0, 0, 0, 0) if (transparent_bg and fmt in ("png", "webp", "tiff")) else (255, 255, 255, 255),
            )
            pil_img = bitmap.to_pil()
            ext_out = "jpg" if fmt == "jpeg" else fmt
            out_img = out_dir / f"{pdf_path.stem}_page_{idx + 1}.{ext_out}"

            if fmt == "jpeg":
                if pil_img.mode != "RGB":
                    pil_img = pil_img.convert("RGB")
                pil_img.save(out_img, format="JPEG", quality=quality, optimize=True)
            elif fmt == "webp":
                pil_img.save(out_img, format="WEBP", quality=quality)
            elif fmt == "png":
                pil_img.save(out_img, format="PNG", optimize=True)
            elif fmt in ("tif", "tiff"):
                pil_img.save(out_img, format="TIFF", compression="tiff_lzw")
            elif fmt == "bmp":
                pil_img.convert("RGB").save(out_img, format="BMP")
            elif fmt == "gif":
                pil_img.convert("P", palette=Image.ADAPTIVE).save(out_img, format="GIF")
            elif fmt == "ico":
                pil_img.resize((256, 256), Image.Resampling.LANCZOS).save(out_img, format="ICO")
            else:
                # Try Pillow generic or ffmpeg fallback
                try:
                    pil_img.save(out_img)
                except Exception:
                    tmp_png = out_dir / f"_tmp_{idx + 1}.png"
                    pil_img.save(tmp_png, format="PNG")
                    res = run_cmd(["ffmpeg", "-y", "-i", str(tmp_png), str(out_img)], timeout=30)
                    if res.returncode != 0 or not out_img.exists():
                        raise RuntimeError(f"Output format '{output_format}' is not supported by local codecs.")
            generated_files.append(out_img)
        doc.close()

    if len(generated_files) == 1:
        return generated_files[0], generated_files

    zip_path = out_dir / f"pdf_to_{output_format.lower()}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in generated_files:
            zf.write(f, arcname=f.name)
    return zip_path, generated_files


def convert_image_tool(
    image_paths: List[Path],
    out_dir: Path,
    operation: str = "convert",
    target_format: str = "png",
    quality: int = 85,
    width: Optional[int] = None,
    height: Optional[int] = None,
    rotate_deg: int = 0,
    crop_pct: Optional[Dict[str, float]] = None,
) -> Path:
    fmt = target_format.lower().strip()
    if fmt == "jpg":
        fmt = "jpeg"
    outputs: List[Path] = []

    for img_path in image_paths:
        img = _load_image_with_fallback(img_path)
        if operation in ("rotate", "crop") or rotate_deg or crop_pct:
            img = _apply_image_transforms(img, rotate_deg=rotate_deg, crop_pct=crop_pct)

        if width or height:
            ow, oh = img.size
            nw = width or int(ow * (height / oh))
            nh = height or int(oh * (width / ow))
            img = img.resize((max(1, nw), max(1, nh)), Image.Resampling.LANCZOS)

        ext_out = "jpg" if fmt == "jpeg" else fmt
        out_file = out_dir / f"{img_path.stem}_processed.{ext_out}"

        if fmt == "jpeg":
            if img.mode != "RGB":
                bg = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode in ("RGBA", "LA"):
                    bg.paste(img, mask=img.split()[-1])
                    img = bg
                else:
                    img = img.convert("RGB")
            img.save(out_file, format="JPEG", quality=max(10, min(100, quality)), optimize=True)
        elif fmt == "webp":
            img.save(out_file, format="WEBP", quality=max(10, min(100, quality)))
        elif fmt == "png":
            img.save(out_file, format="PNG", optimize=True)
        elif fmt in ("tif", "tiff"):
            img.save(out_file, format="TIFF", compression="tiff_lzw")
        elif fmt == "bmp":
            img.convert("RGB").save(out_file, format="BMP")
        elif fmt == "gif":
            img.convert("P", palette=Image.ADAPTIVE).save(out_file, format="GIF")
        elif fmt == "ico":
            img.resize((256, 256), Image.Resampling.LANCZOS).save(out_file, format="ICO")
        else:
            img.save(out_file)
        outputs.append(out_file)

    if len(outputs) == 1:
        return outputs[0]

    zip_path = out_dir / "processed_images.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in outputs:
            zf.write(f, arcname=f.name)
    return zip_path
