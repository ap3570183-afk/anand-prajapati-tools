import json
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from app.engines import doc_pdf, image_pdf, ocr_engine, pdf_editor, pdf_tools
from app.utils.security import (
    cleanup_task,
    create_job_dir,
    save_upload_file,
    validate_pdf_header,
)

router = APIRouter(prefix="/api", tags=["tools"])


def _media_type_for(path: Path) -> str:
    ext = path.suffix.lower()
    mapping = {
        ".pdf": "application/pdf",
        ".zip": "application/zip",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".txt": "text/plain; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
        ".md": "text/markdown; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    }
    return mapping.get(ext, "application/octet-stream")


@router.get("/health")
async def health_check():
    return {"status": "ok", "app": "Anand Prajapati 2.0 Tools"}


@router.get("/capabilities")
async def get_capabilities():
    langs = ocr_engine.get_available_ocr_languages()
    return {
        "ocr_languages": langs,
        "unlimited_usage": True,
        "privacy_policy": "Files are processed ephemerally in isolated temporary directories and automatically deleted immediately after download.",
    }


# 1. Image to PDF
@router.post("/image-to-pdf")
async def api_image_to_pdf(
    files: List[UploadFile] = File(...),
    page_size: str = Form("a4"),
    orientation: str = Form("portrait"),
    margin_mm: float = Form(10.0),
    quality: int = Form(85),
    mode: str = Form("merge"),
    transforms_json: Optional[str] = Form(None),
    custom_width_mm: Optional[float] = Form(None),
    custom_height_mm: Optional[float] = Form(None),
):
    job_dir = create_job_dir()
    try:
        saved = [await save_upload_file(f, job_dir, f"{i:03d}") for i, f in enumerate(files)]
        out_file = image_pdf.images_to_pdf(
            saved, job_dir, page_size, orientation, margin_mm, quality, mode,
            transforms_json, custom_width_mm, custom_height_mm,
        )
        return FileResponse(
            out_file,
            media_type=_media_type_for(out_file),
            filename=out_file.name,
            background=cleanup_task(job_dir),
        )
    except Exception as exc:
        cleanup_task(job_dir)
        raise HTTPException(status_code=400, detail=str(exc))


# 2. PDF to Image
@router.post("/pdf-to-image")
async def api_pdf_to_image(
    files: List[UploadFile] = File(...),
    output_format: str = Form("png"),
    dpi: int = Form(150),
    quality: int = Form(90),
    page_range: Optional[str] = Form("all"),
    transparent_bg: bool = Form(False),
):
    job_dir = create_job_dir()
    try:
        saved = []
        for i, f in enumerate(files):
            p = await save_upload_file(f, job_dir, f"{i:03d}")
            validate_pdf_header(p)
            saved.append(p)
        out_file, _ = image_pdf.pdf_to_images(
            saved, job_dir, output_format, dpi, quality, page_range, transparent_bg
        )
        return FileResponse(
            out_file,
            media_type=_media_type_for(out_file),
            filename=out_file.name,
            background=cleanup_task(job_dir),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# 3. Document to PDF
@router.post("/doc-to-pdf")
async def api_doc_to_pdf(files: List[UploadFile] = File(...)):
    job_dir = create_job_dir()
    try:
        saved = [await save_upload_file(f, job_dir, f"{i:03d}") for i, f in enumerate(files)]
        out_file = doc_pdf.doc_to_pdf(saved, job_dir)
        return FileResponse(
            out_file,
            media_type=_media_type_for(out_file),
            filename=out_file.name,
            background=cleanup_task(job_dir),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# 4. PDF to Document
@router.post("/pdf-to-doc")
async def api_pdf_to_doc(
    files: List[UploadFile] = File(...),
    target_format: str = Form("docx"),
    use_ocr: bool = Form(True),
    ocr_lang: str = Form("eng"),
):
    job_dir = create_job_dir()
    try:
        saved = []
        for i, f in enumerate(files):
            p = await save_upload_file(f, job_dir, f"{i:03d}")
            validate_pdf_header(p)
            saved.append(p)
        out_file = doc_pdf.pdf_to_document(saved, job_dir, target_format, use_ocr, ocr_lang)
        return FileResponse(
            out_file,
            media_type=_media_type_for(out_file),
            filename=out_file.name,
            background=cleanup_task(job_dir),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# 5. Image Tools
@router.post("/image-tools")
async def api_image_tools(
    files: List[UploadFile] = File(...),
    operation: str = Form("convert"),
    target_format: str = Form("png"),
    quality: int = Form(85),
    width: Optional[int] = Form(None),
    height: Optional[int] = Form(None),
    rotate_deg: int = Form(0),
    crop_json: Optional[str] = Form(None),
):
    job_dir = create_job_dir()
    try:
        saved = [await save_upload_file(f, job_dir, f"{i:03d}") for i, f in enumerate(files)]
        crop_pct = json.loads(crop_json) if crop_json else None
        out_file = image_pdf.convert_image_tool(
            saved, job_dir, operation, target_format, quality, width, height, rotate_deg, crop_pct
        )
        return FileResponse(
            out_file,
            media_type=_media_type_for(out_file),
            filename=out_file.name,
            background=cleanup_task(job_dir),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# 6. OCR Preview & Export
@router.post("/ocr/preview")
async def api_ocr_preview(
    file: UploadFile = File(...),
    lang: str = Form("eng"),
    enhance: bool = Form(True),
    dpi: int = Form(200),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        res = ocr_engine.extract_ocr_preview(p, lang=lang, enhance=enhance, dpi=dpi)
        return JSONResponse(res, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/ocr/export")
async def api_ocr_export(
    file: UploadFile = File(...),
    output_format: str = Form("pdf"),
    lang: str = Form("eng"),
    enhance: bool = Form(True),
    edited_text: Optional[str] = Form(None),
    dpi: int = Form(200),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        out_file = ocr_engine.export_ocr_result(p, job_dir, output_format, lang, enhance, edited_text, dpi)
        return FileResponse(
            out_file,
            media_type=_media_type_for(out_file),
            filename=out_file.name,
            background=cleanup_task(job_dir),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# 7. Advanced PDF Editor
@router.post("/editor/inspect")
async def api_editor_inspect(file: UploadFile = File(...), preview_dpi: int = Form(120)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        data = pdf_editor.inspect_pdf_for_editor(p, preview_dpi=preview_dpi)
        return JSONResponse(data, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/editor/apply")
async def api_editor_apply(
    file: UploadFile = File(...),
    spec_json: str = Form(...),
    insert_pdf: Optional[UploadFile] = File(None),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        spec = json.loads(spec_json)
        extra = {}
        if insert_pdf and insert_pdf.filename:
            ins_p = await save_upload_file(insert_pdf, job_dir, "insert")
            validate_pdf_header(ins_p)
            extra["insert_1"] = ins_p
        out_file = pdf_editor.apply_editor_changes(p, job_dir, spec, extra)
        return FileResponse(
            out_file,
            media_type="application/pdf",
            filename=out_file.name,
            background=cleanup_task(job_dir),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# 8. Additional PDF Tools
@router.post("/pdf/merge")
async def api_merge_pdf(files: List[UploadFile] = File(...)):
    job_dir = create_job_dir()
    try:
        saved = []
        for i, f in enumerate(files):
            p = await save_upload_file(f, job_dir, f"{i:03d}")
            validate_pdf_header(p)
            saved.append(p)
        out_file = pdf_tools.merge_pdfs(saved, job_dir)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/split")
async def api_split_pdf(
    file: UploadFile = File(...),
    mode: str = Form("all"),
    page_range: Optional[str] = Form(None),
    every_n: int = Form(1),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.split_pdf(p, job_dir, mode, page_range, every_n)
        return FileResponse(out_file, media_type=_media_type_for(out_file), filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/compress")
async def api_compress_pdf(file: UploadFile = File(...), preset: str = Form("ebook")):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file, stats = pdf_tools.compress_pdf(p, job_dir, preset)
        return FileResponse(
            out_file,
            media_type="application/pdf",
            filename=out_file.name,
            headers={
                "X-Original-Bytes": str(stats["original_bytes"]),
                "X-Compressed-Bytes": str(stats["compressed_bytes"]),
            },
            background=cleanup_task(job_dir),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/organise")
async def api_organise_pdf(file: UploadFile = File(...), pages_json: str = Form(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        pages_spec = json.loads(pages_json)
        out_file = pdf_tools.organise_pdf(p, job_dir, pages_spec)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/rotate")
async def api_rotate_pdf(file: UploadFile = File(...), angle: int = Form(90), page_range: Optional[str] = Form("all")):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.rotate_pdf(p, job_dir, angle, page_range)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/crop")
async def api_crop_pdf(
    file: UploadFile = File(...),
    top_pct: float = Form(0.0),
    right_pct: float = Form(0.0),
    bottom_pct: float = Form(0.0),
    left_pct: float = Form(0.0),
    page_range: Optional[str] = Form("all"),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.crop_pdf(p, job_dir, top_pct, right_pct, bottom_pct, left_pct, page_range)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/repair")
async def api_repair_pdf(file: UploadFile = File(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        out_file = pdf_tools.repair_pdf(p, job_dir)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/extract-pages")
async def api_extract_pages(file: UploadFile = File(...), page_range: str = Form("1")):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.extract_pages(p, job_dir, page_range)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/extract-images")
async def api_extract_images(file: UploadFile = File(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.extract_images_from_pdf(p, job_dir)
        return FileResponse(out_file, media_type=_media_type_for(out_file), filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/extract-text")
async def api_extract_text(file: UploadFile = File(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.extract_text_from_pdf(p, job_dir)
        return FileResponse(out_file, media_type="text/plain; charset=utf-8", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/page-numbers")
async def api_page_numbers(
    file: UploadFile = File(...),
    position: str = Form("bottom-center"),
    start_number: int = Form(1),
    font_size: int = Form(11),
    fmt: str = Form("{n} / {total}"),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.add_page_numbers(p, job_dir, position, start_number, font_size, fmt)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/watermark")
async def api_add_watermark(
    file: UploadFile = File(...),
    text: str = Form("CONFIDENTIAL"),
    opacity: float = Form(0.25),
    angle: int = Form(45),
    font_size: int = Form(48),
    color_hex: str = Form("#64748b"),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.add_watermark(p, job_dir, text, opacity, angle, font_size, color_hex)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/remove-watermark")
async def api_remove_watermark(file: UploadFile = File(...), target_text: Optional[str] = Form(None)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.remove_watermark(p, job_dir, target_text)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/protect")
async def api_protect_pdf(
    file: UploadFile = File(...),
    user_password: str = Form(...),
    owner_password: Optional[str] = Form(None),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.protect_pdf(p, job_dir, user_password, owner_password)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/unlock")
async def api_unlock_pdf(file: UploadFile = File(...), password: str = Form(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.unlock_pdf(p, job_dir, password)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/flatten")
async def api_flatten_pdf(file: UploadFile = File(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.flatten_pdf(p, job_dir)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/create-form")
async def api_create_form(file: UploadFile = File(...), fields_json: str = Form(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        fields = json.loads(fields_json)
        out_file = pdf_tools.create_pdf_form(p, job_dir, fields)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/inspect-form")
async def api_inspect_form(file: UploadFile = File(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        fields = pdf_tools.inspect_form_fields(p)
        return JSONResponse({"fields": fields}, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/fill-form")
async def api_fill_form(file: UploadFile = File(...), values_json: str = Form(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        values = json.loads(values_json)
        out_file = pdf_tools.fill_pdf_form(p, job_dir, values)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/sign")
async def api_sign_pdf(
    file: UploadFile = File(...),
    signature_data_url: str = Form(...),
    page_num: int = Form(1),
    x_pct: float = Form(60.0),
    y_pct: float = Form(80.0),
    width_pct: float = Form(25.0),
    signer_name: Optional[str] = Form(None),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.sign_pdf(p, job_dir, signature_data_url, page_num, x_pct, y_pct, width_pct, signer_name)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/redact")
async def api_redact_pdf(
    file: UploadFile = File(...),
    keywords_csv: Optional[str] = Form(None),
    boxes_json: Optional[str] = Form(None),
    permanent_rasterize: bool = Form(True),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        kws = [k.strip() for k in (keywords_csv or "").split(",") if k.strip()]
        boxes = json.loads(boxes_json) if boxes_json else []
        out_file = pdf_tools.redact_pdf(p, job_dir, kws, boxes, permanent_rasterize)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/compare")
async def api_compare_pdfs(file_a: UploadFile = File(...), file_b: UploadFile = File(...)):
    job_dir = create_job_dir()
    try:
        pa = await save_upload_file(file_a, job_dir, "a")
        pb = await save_upload_file(file_b, job_dir, "b")
        validate_pdf_header(pa)
        validate_pdf_header(pb)
        out_file, _ = pdf_tools.compare_pdfs(pa, pb, job_dir)
        return FileResponse(out_file, media_type="application/zip", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/pdfa")
async def api_pdfa(file: UploadFile = File(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.convert_to_pdfa(p, job_dir)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/inspect-metadata")
async def api_inspect_metadata(file: UploadFile = File(...)):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        meta = pdf_tools.inspect_metadata(p)
        return JSONResponse(meta, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/metadata")
async def api_edit_metadata(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    author: Optional[str] = Form(None),
    subject: Optional[str] = Form(None),
    keywords: Optional[str] = Form(None),
    creator: Optional[str] = Form(None),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.edit_metadata(p, job_dir, {
            "title": title, "author": author, "subject": subject, "keywords": keywords, "creator": creator
        })
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pdf/resize")
async def api_resize_pdf(
    file: UploadFile = File(...),
    page_size: str = Form("a4"),
    orientation: str = Form("portrait"),
    custom_width_mm: Optional[float] = Form(None),
    custom_height_mm: Optional[float] = Form(None),
):
    job_dir = create_job_dir()
    try:
        p = await save_upload_file(file, job_dir)
        validate_pdf_header(p)
        out_file = pdf_tools.resize_pdf_pages(p, job_dir, page_size, orientation, custom_width_mm, custom_height_mm)
        return FileResponse(out_file, media_type="application/pdf", filename=out_file.name, background=cleanup_task(job_dir))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
