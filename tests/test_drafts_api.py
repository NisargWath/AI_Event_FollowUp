import json
import sqlite3

import pytest

from backend import seed
from backend.services.gemini_client import GeminiNotConfiguredError, GeminiTransientError

NOTE = "Met Rahul Mehta (Northwind Logistics). Wants fleet telematics demo. Promised to send demo slots by Friday."
GOOD_BODY = json.dumps({"paragraphs": [
    {"text": "You asked about a fleet telematics demo.", "cites": ["R1"]},
    {"text": "I will send the demo slots by Friday.", "cites": ["P1"]},
]})
BAD_BODY = json.dumps({"paragraphs": [
    {"text": "I will send pricing and a discount by Tuesday.", "cites": ["P1"]},
]})


@pytest.fixture
def seeded(app):
    seed.run(app.config["DATABASE_PATH"])


def rows(app, sql, params=()):
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def make_conversations(client, install_gemini, extraction_json, specs):
    """specs: dicts with text, person, company and optional actions, requests, follow_up, follow_up_evidence."""
    event_id = client.post("/api/events", json={"name": "TechExpo"}).get_json()["id"]
    install_gemini([
        extraction_json(
            person_name=s["person"], company_name=s["company"], evidence=[],
            action_items=s.get("actions", []), customer_requests=s.get("requests", []),
            follow_up=s.get("follow_up", "yes"), follow_up_evidence=s.get("follow_up_evidence"),
        )
        for s in specs
    ])
    for s in specs:
        res = client.post(f"/api/events/{event_id}/notes", json={"notes": [s["text"]]})
        note_id = res.get_json()["notes"][0]["id"]
        assert client.post(f"/api/notes/{note_id}/extract").status_code == 200
    assert client.post(f"/api/events/{event_id}/match").status_code == 200
    built = client.post(f"/api/events/{event_id}/conversations/build")
    assert built.status_code == 200
    return event_id, [c["id"] for c in built.get_json()["conversations"]]


RAHUL = dict(
    text=NOTE, person="Rahul Mehta", company="Northwind Logistics",
    actions=[{"description": "send demo slots", "kind": "promised_to_customer",
              "deadline_phrase": "Friday", "evidence": "Promised to send demo slots by Friday"}],
    requests=[{"text": "fleet telematics demo", "evidence": "fleet telematics demo"}],
)
ADITI = dict(
    text="Aditi Nair (Cobalt Fintech) asked about the fraud API. Said I'd email integration docs.",
    person="Aditi Nair", company="Cobalt Fintech",
    actions=[{"description": "email integration docs", "kind": "promised_to_customer",
              "deadline_phrase": None, "evidence": "email integration docs"}],
    requests=[{"text": "fraud API", "evidence": "fraud API"}],
)
KAVI = dict(
    text="Kavi from Saffron Retail - no need to follow up.", person="Kavi", company="Saffron Retail",
    follow_up="no", follow_up_evidence="no need to follow up",
)


def test_generating_a_draft_for_a_conversation(app, client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(client, install_gemini, extraction_json, [RAHUL])
    install_gemini([GOOD_BODY])
    res = client.post(f"/api/conversations/{conversation_id}/draft")
    draft = res.get_json()
    assert res.status_code == 200
    assert draft["status"] == "draft"
    assert draft["subject"] == "Following up from TechExpo"
    assert "Hi Rahul," in draft["body"]
    assert "I will send the demo slots by Friday." in draft["body"]
    assert draft["body"].rstrip().endswith("[Your name]")
    assert draft["grounding"]["method"] == "gemini"
    assert draft["grounding"]["recipient"]["email"] == "rahul.mehta@northwind-logistics.example"
    assert any("Friday" in n for n in draft["grounding"]["rep_checklist"]["relative_deadlines"])

    fetched = client.get(f"/api/conversations/{conversation_id}/draft").get_json()
    assert fetched["id"] == draft["id"] and fetched["body"] == draft["body"]
    assert rows(app, "SELECT COUNT(*) FROM followup_drafts") == [(1,)]


def test_template_mode_needs_no_gemini(client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(client, install_gemini, extraction_json, [RAHUL])
    install_gemini([])  # any Gemini call would fail
    res = client.post(f"/api/conversations/{conversation_id}/draft?mode=template")
    assert res.status_code == 200
    draft = res.get_json()
    assert draft["grounding"]["method"] == "template"
    assert "I will send demo slots (Friday)." in draft["body"]


def test_a_draft_that_breaks_the_rules_falls_back_to_the_template(client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(client, install_gemini, extraction_json, [RAHUL])
    install_gemini([BAD_BODY, BAD_BODY])
    draft = client.post(f"/api/conversations/{conversation_id}/draft").get_json()
    assert draft["grounding"]["method"] == "template_fallback"
    assert draft["grounding"]["final_violations"]
    assert "discount" not in draft["body"].lower() and "tuesday" not in draft["body"].lower()


def test_no_draft_for_a_conversation_that_needs_no_follow_up(client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(client, install_gemini, extraction_json, [KAVI])
    install_gemini([])
    res = client.post(f"/api/conversations/{conversation_id}/draft")
    assert res.status_code == 409
    assert res.get_json()["error"]["code"] == 409


@pytest.mark.parametrize("error, status", [
    (GeminiNotConfiguredError("GEMINI_API_KEY is not set."), 503),
    (GeminiTransientError("Gemini is unavailable after 3 attempts."), 502),
])
def test_gemini_failures_return_json_errors_and_store_nothing(
        app, client, seeded, install_gemini, extraction_json, error, status):
    _, (conversation_id,) = make_conversations(client, install_gemini, extraction_json, [RAHUL])
    install_gemini([error])
    res = client.post(f"/api/conversations/{conversation_id}/draft")
    assert res.status_code == status
    assert res.get_json()["error"]["code"] == status
    assert rows(app, "SELECT COUNT(*) FROM followup_drafts") == [(0,)]


def test_event_batch_creates_lists_and_reuses_drafts(client, seeded, install_gemini, extraction_json):
    aditi_body = json.dumps({"paragraphs": [
        {"text": "You asked about the fraud API.", "cites": ["R1"]},
        {"text": "I will email the integration docs.", "cites": ["P1"]},
    ]})
    event_id, _ = make_conversations(client, install_gemini, extraction_json, [RAHUL, ADITI, KAVI])
    install_gemini([GOOD_BODY, aditi_body])
    first = client.post(f"/api/events/{event_id}/drafts").get_json()
    assert (first["created"], first["skipped_no_followup"], first["fallback"]) == (2, 1, 0)
    assert first["stopped_early"] is False

    listing = client.get(f"/api/events/{event_id}/drafts").get_json()
    assert listing["count"] == 2
    assert [d["conversation_id"] for d in listing["drafts"]] == sorted(d["conversation_id"] for d in listing["drafts"])

    install_gemini([])
    second = client.post(f"/api/events/{event_id}/drafts").get_json()
    assert (second["reused"], second["created"]) == (2, 0)


def test_batch_stops_early_when_gemini_is_unavailable(client, seeded, install_gemini, extraction_json):
    event_id, _ = make_conversations(client, install_gemini, extraction_json, [RAHUL, ADITI])
    install_gemini([GeminiTransientError("rate limited")])
    body = client.post(f"/api/events/{event_id}/drafts").get_json()
    assert body["stopped_early"] is True
    assert (body["created"], body["not_attempted"]) == (0, 2)


def test_approved_drafts_are_protected(app, client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(client, install_gemini, extraction_json, [RAHUL])
    install_gemini([GOOD_BODY])
    draft = client.post(f"/api/conversations/{conversation_id}/draft").get_json()

    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    conn.execute("UPDATE followup_drafts SET status = 'approved' WHERE id = ?", (draft["id"],))
    conn.commit()
    conn.close()

    install_gemini([GOOD_BODY])
    assert client.post(f"/api/conversations/{conversation_id}/draft").status_code == 409


def test_conversations_cannot_be_rebuilt_once_a_draft_exists(client, seeded, install_gemini, extraction_json):
    event_id, (conversation_id,) = make_conversations(client, install_gemini, extraction_json, [RAHUL])
    install_gemini([GOOD_BODY])
    assert client.post(f"/api/conversations/{conversation_id}/draft").status_code == 200
    assert client.post(f"/api/events/{event_id}/conversations/build").status_code == 409


def test_unknown_ids_and_a_bad_mode(client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(client, install_gemini, extraction_json, [RAHUL])
    assert client.post("/api/conversations/999/draft").status_code == 404
    assert client.get("/api/conversations/999/draft").status_code == 404
    assert client.get(f"/api/conversations/{conversation_id}/draft").status_code == 404  # none generated yet
    assert client.get("/api/events/999/drafts").status_code == 404
    assert client.post("/api/events/999/drafts").status_code == 404
    assert client.post(f"/api/conversations/{conversation_id}/draft?mode=magic").status_code == 400




def test_editing_a_draft_through_the_api(app, client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(
        client, install_gemini, extraction_json, [RAHUL]
    )
    install_gemini([GOOD_BODY])

    original = client.post(
        f"/api/conversations/{conversation_id}/draft"
    ).get_json()

    response = client.put(
        f"/api/conversations/{conversation_id}/draft",
        json={
            "subject": "Updated subject",
            "body": "Updated email body.",
            "review_note": "Corrected wording after reviewing the notes.",
        },
    )

    assert response.status_code == 200
    updated = response.get_json()
    assert updated["id"] == original["id"]
    assert updated["subject"] == "Updated subject"
    assert updated["body"] == "Updated email body."
    assert updated["status"] == "draft"

    audit = rows(
        app,
        "SELECT action, old_value, new_value, note FROM review_decisions "
        "WHERE entity_type = 'draft' AND entity_id = ?",
        (original["id"],),
    )[0]

    assert audit[0] == "edit"
    assert json.loads(audit[1])["subject"] == original["subject"]
    assert json.loads(audit[2])["subject"] == "Updated subject"
    assert audit[3] == "Corrected wording after reviewing the notes."


def test_edit_draft_api_validation(client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(
        client, install_gemini, extraction_json, [RAHUL]
    )
    install_gemini([GOOD_BODY])

    client.post(f"/api/conversations/{conversation_id}/draft")

    response = client.put(
        f"/api/conversations/{conversation_id}/draft",
        json={
            "subject": "",
            "body": "Updated body",
            "review_note": "Correction",
        },
    )

    assert response.status_code == 400


def test_edit_draft_api_requires_json_object(client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(
        client, install_gemini, extraction_json, [RAHUL]
    )

    response = client.put(
        f"/api/conversations/{conversation_id}/draft",
        json=["invalid"],
    )

    assert response.status_code == 400


def test_edit_draft_api_missing_draft_returns_404(
    client, seeded, install_gemini, extraction_json
):
    _, (conversation_id,) = make_conversations(
        client, install_gemini, extraction_json, [RAHUL]
    )

    response = client.put(
        f"/api/conversations/{conversation_id}/draft",
        json={
            "subject": "Subject",
            "body": "Body",
            "review_note": "Reason",
        },
    )

    assert response.status_code == 404


def test_approve_draft_api_and_audit(app, client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(
        client, install_gemini, extraction_json, [RAHUL]
    )
    install_gemini([GOOD_BODY])

    draft = client.post(
        f"/api/conversations/{conversation_id}/draft"
    ).get_json()

    response = client.post(
        f"/api/conversations/{conversation_id}/draft/approve",
        json={"review_note": "Reviewed and approved."},
    )

    assert response.status_code == 200
    assert response.get_json()["status"] == "approved"

    audit = rows(
        app,
        "SELECT action, old_value, new_value, note FROM review_decisions "
        "WHERE entity_type = 'draft' AND entity_id = ?",
        (draft["id"],),
    )[-1]

    assert audit[0] == "approve"
    assert json.loads(audit[1]) == {"status": "draft"}
    assert json.loads(audit[2]) == {"status": "approved"}
    assert audit[3] == "Reviewed and approved."

def test_reject_draft_api(client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(
        client, install_gemini, extraction_json, [RAHUL]
    )
    install_gemini([GOOD_BODY])

    client.post(f"/api/conversations/{conversation_id}/draft")

    response = client.post(
        f"/api/conversations/{conversation_id}/draft/reject",
        json={"review_note": "Recipient details need correction."},
    )

    assert response.status_code == 200
    assert response.get_json()["status"] == "rejected"

def test_mark_draft_sent_api(client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(
        client, install_gemini, extraction_json, [RAHUL]
    )
    install_gemini([GOOD_BODY])

    client.post(f"/api/conversations/{conversation_id}/draft")

    approved = client.post(
        f"/api/conversations/{conversation_id}/draft/approve",
        json={"review_note": "Approved after review."},
    )
    assert approved.status_code == 200

    response = client.post(
        f"/api/conversations/{conversation_id}/draft/mark-sent",
        json={"review_note": "Manually sent by reviewer."},
    )

    assert response.status_code == 200
    assert response.get_json()["status"] == "sent"

def test_draft_review_api_validation(client, seeded, install_gemini, extraction_json):
    _, (conversation_id,) = make_conversations(
        client, install_gemini, extraction_json, [RAHUL]
    )
    install_gemini([GOOD_BODY])

    client.post(f"/api/conversations/{conversation_id}/draft")

    base = f"/api/conversations/{conversation_id}/draft"

    assert client.post(f"{base}/approve").status_code == 400

    assert client.post(
        f"{base}/approve",
        json={"review_note": " "},
    ).status_code == 400

    assert client.post(
        f"{base}/mark-sent",
        json={"review_note": "Not approved yet."},
    ).status_code == 409

    assert client.post(
        f"{base}/approve",
        json={"review_note": "Approved after review."},
    ).status_code == 200

    assert client.post(
        f"{base}/reject",
        json={"review_note": "Cannot reject now."},
    ).status_code == 409



def test_event_drafts_csv_export(
    app, client, seeded, install_gemini, extraction_json
):
    event_id, (conversation_id,) = make_conversations(
        client, install_gemini, extraction_json, [RAHUL]
    )
    install_gemini([GOOD_BODY])

    draft = client.post(
        f"/api/conversations/{conversation_id}/draft"
    ).get_json()

    response = client.get(
        f"/api/events/{event_id}/drafts/export"
    )

    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert f"event_{event_id}_drafts.csv" in response.headers["Content-Disposition"]
    assert "subject" in response.text
    assert "body" in response.text
    assert draft["subject"] in response.text
    assert draft["status"] in response.text

    # Export must not change the draft's status.
    current = client.get(
        f"/api/conversations/{conversation_id}/draft"
    ).get_json()
    assert current["status"] == "draft"

    missing = client.get("/api/events/999999/drafts/export")
    assert missing.status_code == 404