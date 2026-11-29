import os

import pytest

from backend.services import ocr_service

pytestmark = [
    pytest.mark.ocr,
    pytest.mark.skipif(
        os.getenv("RUN_OCR_TESTS") != "1" or not ocr_service.ocr_available(),
        reason="needs EasyOCR installed and RUN_OCR_TESTS=1",
    ),
]


def test_real_ocr_reads_printed_text():
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 120), "Rahul Mehta Northwind Logistics", fontsize=32)
    png = page.get_pixmap(dpi=150).tobytes("png")

    text = ocr_service.read_image_text(png)
    assert "mehta" in text.lower()