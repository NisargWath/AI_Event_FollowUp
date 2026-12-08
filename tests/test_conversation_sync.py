
import sqlite3

from test_conversations_api import run_pipeline
from backend import seed

import pytest


@pytest.fixture
def seeded(app):
    seed.run(app.config["DATABASE_PATH"])

def sync(client, event_id):
    return client.post(f"/api/events/{event_id}/conversations/sync")


def get_rows(app, sql, params=()):
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def test_first_sync_creates_conversations(
    client, seeded, install_gemini, extraction_json
):
    event_id, _ = run_pipeline(
        client, install_gemini, extraction_json,
        [
            dict(
                text="Met Rahul Mehta (Northwind Logistics).",
                person="Rahul Mehta",
                company="Northwind Logistics",
            ),
        ],
    )

    response = sync(client, event_id)

    assert response.status_code == 200
    body = response.get_json()
    assert body["created"] == 1
    assert body["updated"] == 0
    assert body["count"] == 1


def test_sync_preserves_existing_conversation_and_draft(
    client, seeded, install_gemini, extraction_json, app
):
    event_id, _ = run_pipeline(
        client, install_gemini, extraction_json,
        [
            dict(
                text="Met Rahul Mehta (Northwind Logistics).",
                person="Rahul Mehta",
                company="Northwind Logistics",
            ),
        ],
    )

    first = sync(client, event_id).get_json()["conversations"][0]

    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    conn.execute(
        "INSERT INTO followup_drafts (conversation_id, body) VALUES (?, ?)",
        (first["id"], "Original draft"),
    )
    conn.commit()
    conn.close()

    # A second sync must preserve the existing conversation and draft.
    response = sync(client, event_id)

    assert response.status_code == 200
    body = response.get_json()
    assert body["updated"] == 1
    assert body["created"] == 0
    assert body["conversations"][0]["id"] == first["id"]

    drafts = get_rows(
        app,
        "SELECT conversation_id, body FROM followup_drafts",
    )
    assert drafts == [(first["id"], "Original draft")]


def test_sync_creates_a_separate_conversation_for_new_contact(
    client, seeded, install_gemini, extraction_json
):
    event_id, _ = run_pipeline(
        client, install_gemini, extraction_json,
        [
            dict(
                text="Met Rahul Mehta (Northwind Logistics).",
                person="Rahul Mehta",
                company="Northwind Logistics",
            ),
        ],
    )

    first = sync(client, event_id).get_json()["conversations"][0]

    # Add a note for another CRM contact.
    install_gemini([
        extraction_json(
            person_name="Anjali Verma",
            company_name="Helio Grid",
            customer_requests=[],
            action_items=[],
            evidence=[],
            budget_statements=[],
            follow_up="yes",
            follow_up_evidence="asked for a follow-up",
        )
    ])

    note_response = client.post(
        f"/api/events/{event_id}/notes",
        json={"notes": ["Met Anjali Verma from Helio Grid."]},
    )
    note_id = note_response.get_json()["notes"][0]["id"]

    assert client.post(f"/api/notes/{note_id}/extract").status_code == 200
    assert client.post(f"/api/events/{event_id}/match").status_code == 200

    response = sync(client, event_id)

    assert response.status_code == 200
    body = response.get_json()
    assert body["created"] == 1
    assert body["updated"] == 1
    assert body["count"] == 2

    ids = {conv["id"] for conv in body["conversations"]}
    assert first["id"] in ids


def test_sync_refuses_to_merge_existing_conversations(
    client, seeded, install_gemini, extraction_json, app
):
    event_id, note_ids = run_pipeline(
        client, install_gemini, extraction_json,
        [
            dict(
                text="Met Rahul Mehta (Northwind Logistics).",
                person="Rahul Mehta",
                company="Northwind Logistics",
            ),
            dict(
                text="Met Anjali Verma (Helio Grid).",
                person="Anjali Verma",
                company="Helio Grid",
            ),
        ],
    )

    initial = sync(client, event_id)
    assert initial.status_code == 200
    assert initial.get_json()["created"] == 2

    conversations = initial.get_json()["conversations"]
    assert len(conversations) == 2

    first = next(c for c in conversations if c["contact_name"] == "Rahul Mehta")
    second = next(c for c in conversations if c["contact_name"] == "Anjali Verma")

    conn = sqlite3.connect(app.config["DATABASE_PATH"])

    # Preserve a draft on the first conversation.
    conn.execute(
        "INSERT INTO followup_drafts (conversation_id, body) VALUES (?, ?)",
        (first["id"], "Original Rahul draft"),
    )

    # Change Anjali's latest CRM match to Rahul's contact.
    extracted_record_id = conn.execute(
        """
        SELECT id FROM extracted_records
        WHERE note_id = ?
        ORDER BY id DESC LIMIT 1
        """,
        (note_ids[1],),
    ).fetchone()[0]

    conn.execute(
        """
        UPDATE crm_matches
        SET contact_id = ?, account_id = ?, status = 'auto_matched',
            confidence = 1.0
        WHERE extracted_record_id = ?
        """,
        (first["contact_id"], first["account_id"], extracted_record_id),
    )
    conn.commit()
    conn.close()

    response = sync(client, event_id)

    assert response.status_code == 409

    # Both original conversations must remain unchanged.
    remaining = get_rows(
        app,
        "SELECT id FROM conversations WHERE event_id = ? ORDER BY id",
        (event_id,),
    )
    assert remaining == [(first["id"],), (second["id"],)]

    # The original note links must also remain unchanged.
    links = get_rows(
        app,
        """
        SELECT id, conversation_id FROM event_notes
        WHERE event_id = ? ORDER BY id
        """,
        (event_id,),
    )
    assert links == [
        (note_ids[0], first["id"]),
        (note_ids[1], second["id"]),
    ]

    # The draft must remain intact.
    drafts = get_rows(
        app,
        "SELECT conversation_id, body FROM followup_drafts",
    )
    assert drafts == [(first["id"], "Original Rahul draft")]
