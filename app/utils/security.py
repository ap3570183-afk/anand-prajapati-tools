import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import List, Optional, Tuple
from fastapi import HTTPException, UploadFile
from starlette.background import BackgroundTask

PAGE_SIZES_PT = {
    "a4": (595.28, 841.89),
    "a3": (841.89, 1190.55),
    "a5": (419.53, 595.28),
    "letter": (612.0, 792.0),
    "legal": (612.0, 1008.0),
}

ALLOWED_IMAGE_EXTS = {
    ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff",
    ".gif", ".svg", ".heic", ".heif", ".avif", ".ico", ".jfif", ".jp2", ".j2k"
}

ALLOWED_DOC_EXTS = {
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".txt", ".rtf", ".csv", ".odt", ".ods", ".odp",
    ".html", ".htm", ".md", ".markdown", ".epub"
}


def sanitize_filename(filename: Optional[str], default: str = "document") -> str:
    if not filename:
        return default
    name = Path(filename).name
    name = re.sub(r"[^A-Za-z0-9._\-\s]", "_", name).strip()
    return name or default


def create_job_dir() -> Path:
    base = Path(tempfile.gettempdir()) / "ap_tools_jobs"
    base.mkdir(parents=True, exist_ok=True)
    job_dir = base / f"job_{uuid.uuid4().hex}"
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_dir


def cleanup_dir(path: Path) -> None:
    try:
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
    except Exception:
        pass


def cleanup_task(path: Path) -> BackgroundTask:
    return BackgroundTask(cleanup_dir, path)


async def save_upload_file(upload: UploadFile, dest_dir: Path, prefix: str = "") -> Path:
    safe_name = sanitize_filename(upload.filename, "upload.bin")
    if prefix:
        safe_name = f"{prefix}_{safe_name}"
    dest_path = dest_dir / safe_name
    # Prevent overwrite collision
    counter = 1
    while dest_path.exists():
        stem = Path(safe_name).stem
        suffix = Path(safe_name).suffix
        dest_path = dest_dir / f"{stem}_{counter}{suffix}"
        counter += 1

    with open(dest_path, "wb") as f:
        while chunk := await upload.read(1024 * 1024):
            f.write(chunk)
    await upload.close()
    return dest_path


def validate_pdf_header(file_path: Path) -> None:
    try:
        with open(file_path, "rb") as f:
            head = f.read(1024)
        if b"%PDF-" not in head:
            raise HTTPException(status_code=400, detail=f"Invalid PDF file: {file_path.name}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Unable to read PDF file: {exc}")


def parse_page_ranges(range_str: Optional[str], total_pages: int) -> List[int]:
    """Parse 1-based page range string like '1-3, 5' into sorted 0-based page indices."""
    if not range_str or not range_str.strip() or range_str.strip().lower() == "all":
        return list(range(total_pages))

    selected = set()
    for part in range_str.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            bounds = part.split("-", 1)
            try:
                start = int(bounds[0].strip())
                end = int(bounds[1].strip())
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid page range: '{part}'")
            if start < 1 or end > total_pages or start > end:
                raise HTTPException(
                    status_code=400,
                    detail=f"Page range '{part}' out of bounds (1-{total_pages})"
                )
            for p in range(start - 1, end):
                selected.add(p)
        else:
            try:
                p = int(part)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid page number: '{part}'")
            if p < 1 or p > total_pages:
                raise HTTPException(
                    status_code=400,
                    detail=f"Page number {p} out of bounds (1-{total_pages})"
                )
            selected.add(p - 1)

    if not selected:
        raise HTTPException(status_code=400, detail="No valid pages selected.")
    return sorted(selected)


def resolve_page_size(
    page_size: str = "a4",
    orientation: str = "portrait",
    custom_width_mm: Optional[float] = None,
    custom_height_mm: Optional[float] = None,
) -> Optional[Tuple[float, float]]:
    ps = (page_size or "a4").lower().strip()
    if ps == "original":
        return None
    if ps == "custom":
        w_mm = custom_width_mm or 210.0
        h_mm = custom_height_mm or 297.0
        w_pt = w_mm * 72.0 / 25.4
        h_pt = h_mm * 72.0 / 25.4
    else:
        w_pt, h_pt = PAGE_SIZES_PT.get(ps, PAGE_SIZES_PT["a4"])

    if (orientation or "portrait").lower().strip() == "landscape":
        return (max(w_pt, h_pt), min(w_pt, h_pt))
    return (min(w_pt, h_pt), max(w_pt, h_pt))


def run_cmd(cmd: List[str], timeout: int = 120, cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "HOME": "/tmp",
        "TMPDIR": "/tmp",
    }
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def run_libreoffice_convert(input_path: Path, out_dir: Path, target_ext: str = "pdf", timeout: int = 90) -> Path:
    with tempfile.TemporaryDirectory(prefix="lo_prof_") as profile_dir:
        cmd = [
            "libreoffice",
            "--headless",
            "--norestore",
            f"-env:UserInstallation=file://{profile_dir}",
            "--convert-to",
            target_ext,
            "--outdir",
            str(out_dir),
            str(input_path),
        ]
        res = run_cmd(cmd, timeout=timeout)
        expected = out_dir / f"{input_path.stem}.{target_ext.split(':')[0]}"
        if res.returncode != 0 or not expected.exists() or expected.stat().st_size == 0:
            raise HTTPException(
                status_code=500,
                detail=f"LibreOffice conversion failed: {res.stderr or res.stdout or 'Unknown error'}"
            )
        return expected
