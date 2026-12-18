"""DOCX -> PDF via LibreOffice headless (CI/Linux), or MS Word through docx2pdf on Windows."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)
TIMEOUT = 120
WIN_SOFFICE = [r"C:\Program Files\LibreOffice\program\soffice.exe",
               r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"]


def _soffice_candidates() -> list[str]:
    found = [p for p in (shutil.which("soffice"), shutil.which("libreoffice")) if p]
    if sys.platform == "win32":
        found += [p for p in WIN_SOFFICE if os.path.exists(p)]
    return list(dict.fromkeys(found))


def _via_soffice(exe: str, docx: Path) -> Path | None:
    out = docx.with_suffix(".pdf")
    try:
        subprocess.run([exe, "--headless", "--convert-to", "pdf", "--outdir", str(docx.parent), str(docx)],
                       check=True, timeout=TIMEOUT, capture_output=True)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("soffice conversion failed (%s): %s", exe, e)
        return None
    return out if out.exists() else None


def _via_word(docx: Path) -> Path | None:
    try:
        from docx2pdf import convert  # type: ignore[import-not-found]
    except ImportError:
        return None
    out = docx.with_suffix(".pdf")
    try:
        convert(str(docx), str(out))
    except Exception as e:  # noqa: BLE001 - Word automation can fail in many ways
        log.warning("docx2pdf conversion failed: %s", e)
        return None
    return out if out.exists() else None


def to_pdf(docx_path: Path) -> Path | None:
    """Convert next to the DOCX (same stem). Returns the PDF path, or None if no converter worked."""
    docx_path = Path(docx_path).resolve()
    for exe in _soffice_candidates():
        if pdf := _via_soffice(exe, docx_path):
            return pdf
    if sys.platform == "win32":
        return _via_word(docx_path)
    return None


def page_count(pdf: Path) -> int:
    from pypdf import PdfReader

    return len(PdfReader(str(pdf)).pages)
