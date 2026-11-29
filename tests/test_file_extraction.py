import pymupdf
import pytest

from backend.errors import ApiError
from backend.services.file_extraction import extract_text


def error_of(filename, data):
    with pytest.raises(ApiError) as exc:
        extract_text(filename, data)
    return exc.value


def test_txt_is_extracted():
    result = extract_text("notes.txt", b"Met Rahul\n")
    assert result.text.strip() == "Met Rahul"
    assert result.source_type == "typed"
    assert result.filename == "notes.txt"


def test_txt_with_bom():
    assert extract_text("notes.txt", b"\xef\xbb\xbfhello").text == "hello"


def test_txt_rejects_non_utf8():
    assert error_of("notes.txt", b"caf\xe9 note").status_code == 422


def test_txt_rejects_binary():
    assert error_of("notes.txt", b"ab\x00cd").status_code == 422


def test_docx_paragraphs(make_docx):
    result = extract_text("notes.docx", make_docx(["Line one", "Line two"]))
    assert result.text.strip() == "Line one\nLine two"
    assert result.source_type == "docx"


def test_docx_table_cells(make_docx):
    data = make_docx(
        ["Intro"], [["Rahul Mehta", "Northwind"], ["Priya Shah", "Helio Grid"]]
    )
    text = extract_text("notes.docx", data).text
    assert "Rahul Mehta | Northwind" in text
    assert "Priya Shah | Helio Grid" in text


def test_docx_corrupt():
    assert error_of("notes.docx", b"PK\x03\x04garbage").status_code == 422


def test_docx_wrong_content():
    assert error_of("notes.docx", b"hello").status_code == 422


def test_pdf_text(make_pdf):
    result = extract_text("notes.pdf", make_pdf(["Met Rahul Mehta at booth."]))
    assert "Rahul Mehta" in result.text
    assert result.source_type == "pdf"


def test_pdf_multiple_pages(make_pdf):
    text = extract_text("notes.pdf", make_pdf(["Page one note", "Page two note"])).text
    assert "Page one note" in text and "Page two note" in text


def test_pdf_without_text_is_rejected(make_pdf):
    err = error_of("scan.pdf", make_pdf([""]))
    assert err.status_code == 422
    assert "scanned" in err.message


def test_pdf_password_protected(make_pdf):
    data = make_pdf(
        ["secret"], encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o"
    )
    err = error_of("locked.pdf", data)
    assert err.status_code == 422
    assert "password" in err.message


def test_pdf_too_many_pages(make_pdf):
    err = error_of("long.pdf", make_pdf(["x"] * 51))
    assert err.status_code == 422
    assert "pages" in err.message


def test_pdf_wrong_content():
    assert error_of("notes.pdf", b"hello").status_code == 422


def test_unsupported_extension():
    assert error_of("malware.exe", b"abc").status_code == 415


def test_empty_file():
    assert error_of("notes.txt", b"").status_code == 400


def test_filename_path_is_stripped():
    assert extract_text("../../etc/secret.txt", b"hi").filename == "secret.txt"
    assert extract_text("C:\\Users\\me\\notes.txt", b"hi").filename == "notes.txt"