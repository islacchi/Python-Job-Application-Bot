"""Multi-tier resume PDF text extraction with SHA-256 cache.

Tier order (per extraction attempt):
1. pypdf
2. pdfplumber (if pypdf text is empty/insufficient)
3. Tesseract OCR via pdf2image + pytesseract (if still insufficient)

The selected extraction method is logged and cached in SQLite.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

from src.db import get_cached_resume, upsert_resume_cache


class OCRDependencyError(RuntimeError):
    """Raised when OCR fallback is needed but Tesseract/Poppler are unavailable."""


def _vendor_dir() -> Path | None:
    """Locate the optional ``vendor`` folder containing bundled OCR tools.

    Portable builds may ship ``vendor/tesseract/tesseract.exe`` and
    ``vendor/poppler/bin`` next to the executable (or inside the PyInstaller
    bundle).
    """
    candidates: list[Path] = []
    bundle_dir = getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        candidates.append(Path(bundle_dir) / "vendor")
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "vendor")
    candidates.append(Path(__file__).resolve().parent.parent / "vendor")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def sha256_file(path: str) -> str:
    """Compute SHA-256 hex digest for a file's bytes."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _clean_text(text: str) -> str:
    # Normalize whitespace but preserve readable line breaks.
    lines = [line.strip() for line in (text or "").replace("\r", "\n").split("\n")]
    # Collapse excessive blank lines
    cleaned = []
    blank = False
    for line in lines:
        if not line:
            if not blank:
                cleaned.append("")
            blank = True
        else:
            cleaned.append(line)
            blank = False
    return "\n".join(cleaned).strip()


def _is_sufficient(text: str, min_chars: int) -> bool:
    stripped = "".join(ch for ch in (text or "") if not ch.isspace())
    return len(stripped) >= min_chars


def _extract_with_pypdf(path: str) -> str:
    from pypdf import PdfReader  # lazy import

    reader = PdfReader(path)
    parts = []
    for page in reader.pages:
        parts.append(page.extract_text() or "")
    return _clean_text("\n".join(parts))


def _extract_with_pdfplumber(path: str) -> str:
    import pdfplumber  # lazy import

    parts = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
    return _clean_text("\n".join(parts))


def _extract_with_ocr(path: str) -> str:
    """Render PDF pages to images and OCR them with Tesseract.

    Raises OCRDependencyError with a clear message if dependencies are missing.
    """
    # Check tesseract binary
    try:
        import pytesseract  # lazy import
        from pytesseract import TesseractNotFoundError
    except Exception as e:  # pragma: no cover - import error path
        raise OCRDependencyError(
            "pytesseract is not installed. Install Python deps (pip install pytesseract pillow pdf2image) "
            "and ensure Tesseract OCR is installed and on PATH."
        ) from e

    vendor = _vendor_dir()
    if vendor is not None:
        tesseract_exe = vendor / "tesseract" / "tesseract.exe"
        if tesseract_exe.exists():
            pytesseract.pytesseract.tesseract_cmd = str(tesseract_exe)

    try:
        from pdf2image import convert_from_path
    except Exception as e:  # pragma: no cover
        raise OCRDependencyError(
            "pdf2image is not installed. Install it with 'pip install pdf2image' and also install Poppler "
            "(add Poppler 'bin' to PATH or set POPPLER_PATH)."
        ) from e

    # Verify tesseract is actually available
    try:
        _ = pytesseract.get_tesseract_version()
    except Exception as e:
        raise OCRDependencyError(
            "Tesseract OCR is not installed or not on PATH. Install Tesseract "
            "(Windows: 'winget install UB-Mannheim.TesseractOCR' or UB Mannheim installer) "
            "and make sure 'tesseract' is available on PATH."
        ) from e

    poppler_path = os.environ.get("POPPLER_PATH") or None
    if not poppler_path and vendor is not None:
        vendor_poppler = vendor / "poppler" / "bin"
        if vendor_poppler.is_dir():
            poppler_path = str(vendor_poppler)
    try:
        if poppler_path:
            images = convert_from_path(path, dpi=300, poppler_path=poppler_path)
        else:
            images = convert_from_path(path, dpi=300)
    except Exception as e:
        msg = str(e).lower()
        if "poppler" in msg or "pdftoppm" in msg or "page count" in msg or isinstance(e, FileNotFoundError):
            raise OCRDependencyError(
                "Poppler is not installed or not on PATH (required by pdf2image for OCR fallback). "
                "Install Poppler and add its 'bin' folder to PATH, or set POPPLER_PATH to the bin directory."
            ) from e
        raise

    parts = []
    try:
        for image in images:
            try:
                parts.append(pytesseract.image_to_string(image) or "")
            except TesseractNotFoundError as e:
                raise OCRDependencyError(
                    "Tesseract OCR is not installed or not on PATH. Install Tesseract and ensure "
                    "'tesseract' is available on PATH."
                ) from e
    finally:
        # Close PIL images to free resources
        for image in images:
            try:
                image.close()
            except Exception:
                pass

    return _clean_text("\n".join(parts))


def extract_text_from_pdf(
    path: str,
    conn=None,
    force_ocr: bool = False,
    min_chars: int = 100,
) -> tuple[str, str]:
    """Extract text from a PDF using tiered fallback with optional SQLite cache.

    Args:
        path: Path to the resume PDF.
        conn: Optional sqlite3 connection (enables cache read/write).
        force_ocr: If True, bypass cache and force OCR extraction.
        min_chars: Minimum non-whitespace characters to consider extraction sufficient.

    Returns:
        (extracted_text, extraction_method) where extraction_method is one of
        'pypdf', 'pdfplumber', 'tesseract_ocr'.

    Raises:
        FileNotFoundError: if the PDF does not exist.
        OCRDependencyError: if OCR is required but dependencies are missing.
        RuntimeError: if no text could be extracted by any tier.
    """
    pdf_path = Path(path)
    if not pdf_path.exists():
        raise FileNotFoundError(f"Resume PDF not found: {pdf_path}")

    file_hash = sha256_file(str(pdf_path))

    # Cache lookup (unless force_ocr)
    if conn is not None and not force_ocr:
        cached = get_cached_resume(conn, file_hash)
        if cached and cached.get("extracted_text"):
            print(
                f"[resume_parser] Cache hit for {pdf_path.name} (sha256={file_hash[:12]}..., method={cached['extraction_method']})"
            )
            return cached["extracted_text"], cached["extraction_method"]

    method_used = None
    text = ""

    if force_ocr:
        print(f"[resume_parser] --force-ocr enabled: using Tesseract OCR for {pdf_path.name}")
        text = _extract_with_ocr(str(pdf_path))
        method_used = "tesseract_ocr"
        if not _is_sufficient(text, min_chars):
            raise RuntimeError(
                "OCR extraction completed but produced insufficient text. "
                "Check the PDF quality or OCR installation."
            )
    else:
        # Tier 1: pypdf
        print(f"[resume_parser] Trying pypdf extraction for {pdf_path.name}...")
        try:
            text = _extract_with_pypdf(str(pdf_path))
        except Exception as e:
            print(f"[resume_parser] pypdf failed: {e}")
            text = ""
        if _is_sufficient(text, min_chars):
            method_used = "pypdf"
        else:
            print("[resume_parser] pypdf text insufficient; falling back to pdfplumber...")

            # Tier 2: pdfplumber
            try:
                text = _extract_with_pdfplumber(str(pdf_path))
            except Exception as e:
                print(f"[resume_parser] pdfplumber failed: {e}")
                text = ""
            if _is_sufficient(text, min_chars):
                method_used = "pdfplumber"
            else:
                print("[resume_parser] pdfplumber text insufficient; falling back to Tesseract OCR...")

                # Tier 3: OCR
                text = _extract_with_ocr(str(pdf_path))
                method_used = "tesseract_ocr"
                if not _is_sufficient(text, min_chars):
                    raise RuntimeError(
                        "All extraction tiers (pypdf, pdfplumber, tesseract_ocr) produced insufficient text. "
                        "The PDF may be empty or unreadable."
                    )

    print(f"[resume_parser] Extraction complete (method={method_used}, chars={len(text)})")

    # Cache write
    if conn is not None and method_used:
        upsert_resume_cache(conn, file_hash, text, method_used)
        print(f"[resume_parser] Cached extraction in resume_cache (sha256={file_hash[:12]}...)")

    return text, method_used or "unknown"
