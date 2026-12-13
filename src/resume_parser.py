"""Validated resume extraction for PDF, DOCX, and TXT files with scanned-PDF and zip-bomb guards."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}


class ResumeValidationError(ValueError):
    """Raised when an uploaded CV fails type, size, page-count, or text-extraction checks."""


def _clean(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _check_docx_bomb(data: bytes, max_unzipped_mb: int) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            total = sum(info.file_size for info in zf.infolist())
    except zipfile.BadZipFile as exc:
        raise ResumeValidationError("Could not read this DOCX file. Please ensure it is a valid Word document.") from exc
    limit = max_unzipped_mb * 1024 * 1024
    if total > limit:
        raise ResumeValidationError(
            f"DOCX expands to {total / (1024 * 1024):.1f} MB. Maximum allowed is {max_unzipped_mb} MB."
        )


def extract_resume_text(
    data: bytes,
    filename: str,
    max_mb: int = 5,
    max_pdf_pages: int = 15,
    max_docx_unzipped_mb: int = 40,
) -> str:
    if not data:
        raise ResumeValidationError("The uploaded file is empty.")

    if len(data) > max_mb * 1024 * 1024:
        raise ResumeValidationError(
            f"File is too large ({len(data) / (1024 * 1024):.1f} MB). Maximum allowed size is {max_mb} MB."
        )

    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ResumeValidationError(
            f"Unsupported file type '{ext or 'unknown'}'. Please upload a PDF, DOCX, or TXT file."
        )

    if ext == ".pdf":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
        except Exception as exc:
            raise ResumeValidationError(
                "Could not open this PDF file. Please check that it is not corrupted or password-protected."
            ) from exc

        if len(reader.pages) > max_pdf_pages:
            raise ResumeValidationError(
                f"PDF has {len(reader.pages)} pages. Maximum allowed is {max_pdf_pages} pages."
            )

        text = _clean("\n".join((p.extract_text() or "") for p in reader.pages))
        if len(text) < 40:
            raise ResumeValidationError(
                "This PDF appears to be a scanned image with no selectable text. "
                "Please export it as a text-based PDF/DOCX, or use the built-in CV Builder."
            )
        return text

    if ext == ".docx":
        _check_docx_bomb(data, max_docx_unzipped_mb)
        from docx import Document

        try:
            doc = Document(io.BytesIO(data))
        except Exception as exc:
            raise ResumeValidationError("Could not read this DOCX file. Please ensure it is a valid Word document.") from exc

        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if txt:
                    parts.append(txt)
        text = _clean("\n".join(parts))
        if len(text) < 40:
            raise ResumeValidationError("Not enough readable text was found in this DOCX file.")
        return text

    text = _clean(data.decode("utf-8", errors="ignore"))
    if len(text) < 40:
        raise ResumeValidationError("Not enough text was found in this file. Please upload a complete resume.")
    return text
