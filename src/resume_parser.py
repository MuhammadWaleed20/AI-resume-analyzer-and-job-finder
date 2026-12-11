"""Extract clean text from PDF, DOCX, and TXT resumes."""

from __future__ import annotations

import io
import re
from pathlib import Path


def _clean(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_resume_text(data: bytes, filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return _clean("\n".join((p.extract_text() or "") for p in reader.pages))

    if ext == ".docx":
        from docx import Document

        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if txt:
                    parts.append(txt)
        return _clean("\n".join(parts))

    if ext in {".txt", ".md"}:
        return _clean(data.decode("utf-8", errors="ignore"))

    raise ValueError(f"Unsupported file type '{ext}'. Upload a .pdf, .docx, or .txt resume.")
