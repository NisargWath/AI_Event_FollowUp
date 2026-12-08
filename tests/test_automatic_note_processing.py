from backend import create_app, seed

from backend.services.gemini_client import GeminiRequestError

from conftest import FakeGemini


def test_adding_note_automatically_extracts_and_matches(
    tmp_path, extraction_json
):
    app = create_app({
        "TESTING": True,
        "GEMINI_API_KEY": "",
        "AUTO_PROCESS_NOTES": True,
        "UPLOAD_FOLDER": str(tmp_path / "uploads"),
        "DATABASE_PATH": str(tmp_path / "test.db"),
    })
    seed.run(app.config["DATABASE_PATH"])
    fake = FakeGemini([extraction_json()])
    app.extensions["gemini"] = fake

    client = app.test_client()

    event_response = client.post(
        "/api/events",
        json={
            "name": "Automation Test Event",
            "event_date": "2026-12-08",
            "location": "Pune",
        },
    )
    assert event_response.status_code == 201

    event_id = event_response.get_json()["id"]

    response = client.post(
        f"/api/events/{event_id}/notes",
        json={
            "notes": [
                "Met Rahul Mehta from Northwind Logistics. "
                "He wants a fleet telematics demo. "
                "Promised to send demo slots."
            ]
        },
    )

    assert response.status_code == 201
    data = response.get_json()

    assert data["count"] == 1
    assert data["processing"]["count"] == 1

    processed = data["processing"]["processed"][0]

    assert processed["extraction_status"] == "valid"
    assert processed["matching_status"] == "auto_matched"
    assert processed["confidence"] >= 0.75

    assert len(fake.calls) == 1


def test_note_is_saved_when_automatic_extraction_fails(
    tmp_path,
):
    app = create_app({
        "TESTING": True,
        "GEMINI_API_KEY": "",
        "AUTO_PROCESS_NOTES": True,
        "UPLOAD_FOLDER": str(tmp_path / "uploads"),
        "DATABASE_PATH": str(tmp_path / "test.db"),
    })
    seed.run(app.config["DATABASE_PATH"])

    fake = FakeGemini([
        GeminiRequestError("Simulated Gemini request failure")
    ])
    app.extensions["gemini"] = fake

    client = app.test_client()

    event_response = client.post(
        "/api/events",
        json={
            "name": "Automation Failure Test",
            "event_date": "2026-12-08",
            "location": "Pune",
        },
    )
    event_id = event_response.get_json()["id"]

    response = client.post(
        f"/api/events/{event_id}/notes",
        json={
            "notes": ["Met a potential customer at the event."]
        },
    )

    assert response.status_code == 201
    data = response.get_json()

    assert data["count"] == 1
    assert data["processing"]["processed"][0]["extraction_status"] == "error"

    notes_response = client.get(
        f"/api/events/{event_id}/notes"
    )

    assert notes_response.status_code == 200
    assert len(notes_response.get_json()["notes"]) == 1
