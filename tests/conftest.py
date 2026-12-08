import io
import json

import pytest

from backend import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "GEMINI_API_KEY": "",
            "AUTO_PROCESS_NOTES": False,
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


class FakeGemini:
    """Stands in for GeminiClient. Each outcome is a JSON string or an exception."""

    model = "fake-model"

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def generate_json(self, system_instruction, user_prompt, schema):
        self.calls.append(user_prompt)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def install_gemini(app):
    def _install(outcomes):
        fake = FakeGemini(outcomes)
        app.extensions["gemini"] = fake
        return fake

    return _install


@pytest.fixture
def extraction_json():
    """Build a model response. Defaults are fully grounded in the note used by the tests."""

    def _make(**overrides) -> str:
        data = {
            "person_name": "Rahul Mehta",
            "company_name": "Northwind Logistics",
            "role_title": None,
            "conversation_topic": "fleet telematics demo",
            "customer_requests": [
                {"text": "wants a fleet telematics demo", "evidence": "Wants fleet telematics demo"}
            ],
            "budget_statements": [],
            "action_items": [
                {
                    "description": "send demo slots",
                    "kind": "promised_to_customer",
                    "deadline_phrase": None,
                    "evidence": "Promised to send demo slots",
                }
            ],
            "urgency": None,
            "urgency_evidence": None,
            "follow_up": "yes",
            "follow_up_evidence": None,
            "needs_human_review": False,
            "review_reasons": [],
            "evidence": [{"field": "person_name", "quote": "Rahul Mehta"}],
        }
        data.update(overrides)
        return json.dumps(data)

    return _make