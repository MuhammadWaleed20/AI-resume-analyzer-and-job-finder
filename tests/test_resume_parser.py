import io

import pytest
from pypdf import PdfWriter

from src.resume_parser import ResumeValidationError, extract_resume_text


def test_valid_txt_resume():
    text = "Sara Ahmed\nBS Artificial Intelligence student skilled in Python, C++, NLP, and FastAPI."
    out = extract_resume_text(text.encode("utf-8"), "cv.txt")
    assert "Sara Ahmed" in out


def test_rejects_unsupported_extension():
    with pytest.raises(ResumeValidationError, match="Unsupported file type"):
        extract_resume_text(b"hello world" * 10, "cv.exe")


def test_rejects_oversized_file():
    with pytest.raises(ResumeValidationError, match="too large"):
        extract_resume_text(b"a" * (2 * 1024 * 1024), "cv.txt", max_mb=1)


def test_detects_scanned_pdf_with_no_text():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    with pytest.raises(ResumeValidationError, match="scanned image"):
        extract_resume_text(buf.getvalue(), "scanned.pdf")


def test_rejects_pdf_over_page_limit():
    writer = PdfWriter()
    for _ in range(4):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    with pytest.raises(ResumeValidationError, match="Maximum allowed is 2 pages"):
        extract_resume_text(buf.getvalue(), "long.pdf", max_pdf_pages=2)
