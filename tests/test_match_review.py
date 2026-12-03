
import sqlite3
import json

import pytest

from backend import seed


@pytest.fixture
def seeded(app):
    seed.run(app.config["DATABASE_PATH"])


def prepare_note(client, install_gemini, extraction_json):
    event = client.post(
        "/api/events",
        json={"name": "TechExpo"},
    ).get_json()

    note = client.post(
        f"/api/events/{event['id']}/notes",
        json={"notes": ["Met Sandy about a demo."]},
    ).get_json()["notes"][0]

    install_gemini([
        extraction_json(
            person_name="Sandy",
            company_name=None,
            customer_requests=[],
            action_items=[],
            evidence=[],
        )
    ])

    assert client.post(
        f"/api/notes/{note['id']}/extract"
    ).status_code == 200

    match = client.post(
        f"/api/notes/{note['id']}/match"
    )

    assert match.status_code == 200
    return note["id"]


def test_reviewer_can_confirm_existing_contact(
    app, client, seeded, install_gemini, extraction_json
):
    note_id = prepare_note(client, install_gemini, extraction_json)

    response = client.post(
        f"/api/notes/{note_id}/match/confirm",
        json={
            "contact_id": 5,
            "note": "Confirmed with attendee.",
        },
    )

    assert response.status_code == 200
    body = response.get_json()

    assert body["status"] == "confirmed"
    assert body["contact_id"] == 5
    assert body["rebuild_required"] is True

    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM review_decisions "
            "WHERE entity_type = 'crm_match' AND action = 'confirm'"
        ).fetchone()[0] == 1
    finally:
        conn.close()


def test_reviewer_can_confirm_new_contact_without_creating_crm_row(
    app, client, seeded, install_gemini, extraction_json
):
    note_id = prepare_note(client, install_gemini, extraction_json)

    response = client.post(
        f"/api/notes/{note_id}/match/confirm",
        json={
            "resolution": "not_in_crm",
            "new_contact": {
                "name": "Sandy",
                "company": "Northwind Logistics",
                "email": "sandy@example.com",
            },
            "note": "Attendee confirmed as a new contact.",
        },
    )

    assert response.status_code == 200
    body = response.get_json()

    assert body["status"] == "confirmed"
    assert body["contact_id"] is None
    assert body["resolution"]["type"] == "new_contact"
    assert body["rebuild_required"] is True

    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM contacts"
        ).fetchone()[0] == 28

        row = conn.execute(
            "SELECT candidates_json FROM crm_matches"
        ).fetchone()

        payload = json.loads(row[0])
        assert payload["resolution"]["name"] == "Sandy"
        assert payload["resolution"]["email"] == "sandy@example.com"
    finally:
        conn.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"contact_id": 999, "note": "Invalid contact"},
        {"contact_id": 5},
        {"contact_id": 5, "new_contact": {}, "note": "Both supplied"},
        {"resolution": "not_in_crm", "new_contact": {}, "note": "Missing name"},
    ],
)
def test_invalid_match_confirmations_are_rejected(
    client, seeded, install_gemini, extraction_json, payload
):
    note_id = prepare_note(client, install_gemini, extraction_json)

    response = client.post(
        f"/api/notes/{note_id}/match/confirm",
        json=payload,
    )

    assert response.status_code in (400, 404)
