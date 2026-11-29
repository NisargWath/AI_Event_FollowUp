import io

import pytest

from backend import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "GEMINI_API_KEY": "",
            "UPLOAD_FOLDER": str(tmp_path / "uploads"),
            "DATABASE_PATH": str(tmp_path / "test.db"),
        }
    )


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def make_docx():
    def _make(paragraphs, table_rows=None) -> bytes:
        import docx

        document = docx.Document()
        for text in paragraphs:
            document.add_paragraph(text)
        if table_rows:
            table = document.add_table(rows=len(table_rows), cols=len(table_rows[0]))
            for r, row in enumerate(table_rows):
                for c, value in enumerate(row):
                    table.cell(r, c).text = value
        buf = io.BytesIO()
        document.save(buf)
        return buf.getvalue()

    return _make


@pytest.fixture
def make_pdf():
    def _make(pages, **save_kwargs) -> bytes:
        import pymupdf

        doc = pymupdf.open()
        for text in pages:
            page = doc.new_page()
            if text:
                page.insert_text((72, 72), text)
        data = doc.tobytes(**save_kwargs)
        doc.close()
        return data

    return _make