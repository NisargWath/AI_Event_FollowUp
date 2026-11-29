import io

import pytest

from backend.errors import ApiError
from backend.services import ocr_service
from backend.services.file_extraction import extract_text

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 32


def fake_ocr(monkeypatch, text="Met Rahul\nMehta at booth"):
    monkeypatch.setattr(ocr_service, "read_image_text", lambda data: text)


def raise_in_ocr(monkeypatch, exc):
    def _raise(data):
        raise exc

    monkeypatch.setattr(ocr_service, "read_image_text", _raise)


def error_of(filename, data):
    with pytest.raises(ApiError) as exc:
        extract_text(filename, data)
    return exc.value


def make_event(client):
    return client.post("/api/events", json={"name": "TechExpo"}).get_json()["id"]


def upload(client, event_id, *files):
    data = {"file": [(io.BytesIO(content), name) for name, content in files]}
    return client.post(
        f"/api/events/{event_id}/uploads", data=data, content_type="multipart/form-data"
    )


def test_png_text_via_ocr(monkeypatch):
    fake_ocr(monkeypatch)
    result = extract_text("card.png", PNG)
    assert result.text == "Met Rahul\nMehta at booth"
    assert result.source_type == "image"
    assert result.filename == "card.png"


@pytest.mark.parametrize("filename", ["photo.jpg", "photo.jpeg"])
def test_jpeg_extensions_accepted(monkeypatch, filename):
    fake_ocr(monkeypatch)
    assert extract_text(filename, JPEG).source_type == "image"


def test_image_wrong_content_rejected(monkeypatch):
    fake_ocr(monkeypatch)
    assert error_of("card.png", b"hello").status_code == 422


def test_png_extension_with_jpeg_content_rejected(monkeypatch):
    fake_ocr(monkeypatch)
    assert error_of("card.png", JPEG).status_code == 422


def test_ocr_not_installed_returns_503(monkeypatch):
    raise_in_ocr(monkeypatch, ocr_service.OcrUnavailableError(
        "Image OCR is not installed. Install it with: pip install -r requirements-ocr.txt"))
    err = error_of("card.png", PNG)
    assert err.status_code == 503
    assert "requirements-ocr.txt" in err.message


def test_ocr_no_text_returns_422(monkeypatch):
    fake_ocr(monkeypatch, text="   ")
    err = error_of("card.png", PNG)
    assert err.status_code == 422
    assert "no text" in err.message


def test_ocr_failure_returns_422(monkeypatch):
    raise_in_ocr(monkeypatch, RuntimeError("model crashed"))
    err = error_of("card.png", PNG)
    assert err.status_code == 422
    assert "model crashed" not in err.message  # internals are not leaked


def test_oversized_image_returns_422(monkeypatch):
    raise_in_ocr(monkeypatch, ocr_service.ImageTooLargeError("image is too big"))
    assert error_of("card.png", PNG).status_code == 422


def test_ocr_service_reports_unavailable(monkeypatch):
    monkeypatch.setattr(ocr_service, "ocr_available", lambda: False)
    with pytest.raises(ocr_service.OcrUnavailableError):
        ocr_service.read_image_text(PNG)


def test_upload_image_creates_note_with_image_source_type(client, monkeypatch):
    fake_ocr(monkeypatch)
    eid = make_event(client)
    res = upload(client, eid, ("card.png", PNG))
    assert res.status_code == 201
    note = res.get_json()["notes"][0]
    assert note["source_type"] == "image"
    assert note["source_filename"] == "card.png"
    assert note["raw_text"] == "Met Rahul\nMehta at booth"


def test_image_upload_without_ocr_returns_503_json(client, monkeypatch):
    raise_in_ocr(monkeypatch, ocr_service.OcrUnavailableError("Image OCR is not installed."))
    eid = make_event(client)
    res = upload(client, eid, ("card.png", PNG))
    assert res.status_code == 503
    assert res.get_json()["error"]["code"] == 503


def test_failing_image_rejects_whole_upload(client, monkeypatch):
    raise_in_ocr(monkeypatch, RuntimeError("boom"))
    eid = make_event(client)
    res = upload(client, eid, ("good.txt", b"A fine note"), ("card.png", PNG))
    assert res.status_code == 422
    assert client.get(f"/api/events/{eid}/notes").get_json()["notes"] == []