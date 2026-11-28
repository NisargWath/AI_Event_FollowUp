import pytest

from backend import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(
        {"TESTING": True, "GEMINI_API_KEY": "", "UPLOAD_FOLDER": str(tmp_path)}
    )


@pytest.fixture
def client(app):
    return app.test_client()