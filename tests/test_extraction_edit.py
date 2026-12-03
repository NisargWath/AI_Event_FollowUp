
import json
import sqlite3
from test_extraction_api import NOTE, make_notes, extract

def get_db_connection(app):
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    conn.row_factory = sqlite3.Row
    return conn


def test_human_edit_creates_new_version_and_audit(
    app, client, install_gemini, extraction_json
):
    install_gemini([extraction_json()])
    _, (note_id,) = make_notes(client, [NOTE])

    original = extract(client, note_id).get_json()
    edited_extraction = json.loads(extraction_json())
    edited_extraction["conversation_topic"] = "fleet telematics pilot"

    response = client.post(
        f"/api/notes/{note_id}/extraction/edit",
        json={
            "record_id": original["id"],
            "extraction": edited_extraction,
            "note": "Corrected the conversation topic.",
        },
    )

    assert response.status_code == 200
    edited = response.get_json()

    assert edited["id"] != original["id"]
    assert edited["status"] == "edited"
    assert edited["supersedes_record_id"] == original["id"]
    assert edited["extraction"]["conversation_topic"] == "fleet telematics pilot"
    assert edited["rebuild_required"] is True

    conn = get_db_connection(app)
    try:
        old_record = conn.execute(
            "SELECT * FROM extracted_records WHERE id = ?",
            (original["id"],),
        ).fetchone()

        assert old_record["status"] == "valid"
        assert json.loads(old_record["extraction_json"])["conversation_topic"] == "fleet telematics demo"

        audit = conn.execute(
            """
            SELECT * FROM review_decisions
            WHERE entity_type = 'extracted_record' AND entity_id = ?
            """,
            (edited["id"],),
        ).fetchone()

        assert audit is not None
        assert audit["action"] == "edit"
        assert audit["note"] == "Corrected the conversation topic."
        assert json.loads(audit["old_value"])["record_id"] == original["id"]
        assert json.loads(audit["new_value"])["supersedes_record_id"] == original["id"]
    finally:
        conn.close()

    latest = client.get(f"/api/notes/{note_id}/extraction").get_json()
    assert latest["id"] == edited["id"]


def test_human_edit_rejects_invalid_extraction(
    client, install_gemini, extraction_json
):
    install_gemini([extraction_json()])
    _, (note_id,) = make_notes(client, [NOTE])
    original = extract(client, note_id).get_json()

    invalid = json.loads(extraction_json())
    invalid["follow_up"] = "maybe"

    response = client.post(
        f"/api/notes/{note_id}/extraction/edit",
        json={
            "record_id": original["id"],
            "extraction": invalid,
            "note": "Testing invalid data.",
        },
    )

    assert response.status_code == 400


def test_human_edit_requires_review_note(
    client, install_gemini, extraction_json
):
    install_gemini([extraction_json()])
    _, (note_id,) = make_notes(client, [NOTE])
    original = extract(client, note_id).get_json()

    response = client.post(
        f"/api/notes/{note_id}/extraction/edit",
        json={
            "record_id": original["id"],
            "extraction": json.loads(extraction_json()),
            "note": "   ",
        },
    )

    assert response.status_code == 400


def test_human_edit_rejects_stale_record(
    client, install_gemini, extraction_json
):
    install_gemini([extraction_json(), extraction_json()])
    _, (note_id,) = make_notes(client, [NOTE])

    first = extract(client, note_id).get_json()
    second = extract(client, note_id, force=True).get_json()

    assert second["id"] != first["id"]

    response = client.post(
        f"/api/notes/{note_id}/extraction/edit",
        json={
            "record_id": first["id"],
            "extraction": json.loads(extraction_json()),
            "note": "Attempting to edit an outdated version.",
        },
    )

    assert response.status_code == 409


def test_human_edit_returns_404_without_extraction(client):
    _, (note_id,) = make_notes(client, [NOTE])

    response = client.post(
        f"/api/notes/{note_id}/extraction/edit",
        json={
            "record_id": 1,
            "extraction": {},
            "note": "No extraction exists.",
        },
    )

    assert response.status_code == 404


def test_human_edit_rolls_back_when_audit_insert_fails(
    app, client, install_gemini, extraction_json
):
    install_gemini([extraction_json()])
    _, (note_id,) = make_notes(client, [NOTE])
    original = extract(client, note_id).get_json()

    conn = get_db_connection(app)
    try:
        before = conn.execute(
            "SELECT COUNT(*) FROM extracted_records"
        ).fetchone()[0]

        conn.execute("""
            CREATE TRIGGER fail_extraction_audit
            BEFORE INSERT ON review_decisions
            WHEN NEW.entity_type = 'extracted_record'
            BEGIN
                SELECT RAISE(ABORT, 'forced audit failure');
            END
        """)
        conn.commit()
    finally:
        conn.close()

    response = client.post(
        f"/api/notes/{note_id}/extraction/edit",
        json={
            "record_id": original["id"],
            "extraction": json.loads(extraction_json()),
            "note": "Testing transaction rollback.",
        },
    )

    assert response.status_code == 500

    conn = get_db_connection(app)
    try:
        after = conn.execute(
            "SELECT COUNT(*) FROM extracted_records"
        ).fetchone()[0]

        assert after == before
    finally:
        conn.close()
