import sqlite3

import pytest

from backend import seed


@pytest.fixture
def seeded(app):
    seed.run(app.config["DATABASE_PATH"])


def rows(app, sql, params=()):
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def run_pipeline(client, install_gemini, extraction_json, specs):
    """specs: dicts with text, person, company and optional follow_up, follow_up_evidence, budgets."""
    event_id = client.post("/api/events", json={"name": "TechExpo"}).get_json()["id"]
    install_gemini([
        extraction_json(
            person_name=s["person"], company_name=s["company"],
            customer_requests=[], action_items=[], evidence=[],
            budget_statements=s.get("budgets", []),
            follow_up=s.get("follow_up", "yes"), follow_up_evidence=s.get("follow_up_evidence"),
        )
        for s in specs
    ])
    note_ids = []
    for s in specs:
        res = client.post(f"/api/events/{event_id}/notes", json={"notes": [s["text"]]})
        note_id = res.get_json()["notes"][0]["id"]
        assert client.post(f"/api/notes/{note_id}/extract").status_code == 200
        note_ids.append(note_id)
    assert client.post(f"/api/events/{event_id}/match").status_code == 200
    return event_id, note_ids


def build(client, event_id):
    return client.post(f"/api/events/{event_id}/conversations/build")


def test_notes_about_one_person_become_one_conversation(client, seeded, install_gemini, extraction_json):
    event_id, note_ids = run_pipeline(client, install_gemini, extraction_json, [
        dict(text="Met Rahul Mehta (Northwind Logistics) at the booth.", person="Rahul Mehta", company="Northwind Logistics"),
        dict(text="Rahul Mehta from Northwind Logistics emailed again.", person="Rahul Mehta", company="Northwind Logistics"),
    ])
    res = build(client, event_id)
    body = res.get_json()
    assert res.status_code == 200
    assert body["count"] == 1
    conversation = body["conversations"][0]
    assert conversation["contact_name"] == "Rahul Mehta"
    assert conversation["facts"]["note_ids"] == note_ids
    notes = client.get(f"/api/events/{event_id}/notes").get_json()["notes"]
    assert {n["conversation_id"] for n in notes} == {conversation["id"]}


def test_weak_note_is_attached_by_context(client, seeded, install_gemini, extraction_json):
    event_id, (first, second) = run_pipeline(client, install_gemini, extraction_json, [
        dict(text="Met Anjali Verma (Helio Grid) at the booth.", person="Anjali Verma", company="Helio Grid"),
        dict(text="Anjali asked about pricing.", person="Anjali", company=None),
    ])
    body = build(client, event_id).get_json()
    assert body["count"] == 1
    conversation = body["conversations"][0]
    assert conversation["facts"]["attached_by_context"] == [second]
    assert conversation["needs_human_review"] is False


def test_unresolved_note_gets_its_own_conversation_for_review(client, seeded, install_gemini, extraction_json):
    event_id, _ = run_pipeline(client, install_gemini, extraction_json, [
        dict(text="Met Sandy at the booth.", person="Sandy", company=None),
    ])
    conversation = build(client, event_id).get_json()["conversations"][0]
    assert conversation["contact_id"] is None
    assert conversation["needs_human_review"] is True
    assert any("too close" in r for r in conversation["facts"]["review_reasons"])


def test_conflicting_budgets_flag_the_conversation(client, seeded, install_gemini, extraction_json):
    event_id, _ = run_pipeline(client, install_gemini, extraction_json, [
        dict(text="Rohan Sethi (Tessera Telecom): budget around 35k USD.", person="Rohan Sethi",
             company="Tessera Telecom", budgets=["budget around 35k USD"]),
        dict(text="Rohan Sethi (Tessera Telecom): budget is 50k USD actually.", person="Rohan Sethi",
             company="Tessera Telecom", budgets=["budget is 50k USD actually"]),
    ])
    conversation = build(client, event_id).get_json()["conversations"][0]
    assert conversation["has_conflict"] is True
    assert conversation["needs_human_review"] is True
    assert conversation["facts"]["conflicts"][0]["type"] == "budget_amount_mismatch"


def test_explicit_no_follow_up_conversation(client, seeded, install_gemini, extraction_json):
    event_id, _ = run_pipeline(client, install_gemini, extraction_json, [
        dict(text="Kavi from Saffron Retail - no need to follow up.", person="Kavi", company="Saffron Retail",
             follow_up="no", follow_up_evidence="no need to follow up"),
    ])
    conversation = build(client, event_id).get_json()["conversations"][0]
    assert conversation["followup_required"] is False
    assert conversation["needs_human_review"] is False


def test_rebuild_replaces_the_conversations(app, client, seeded, install_gemini, extraction_json):
    event_id, _ = run_pipeline(client, install_gemini, extraction_json, [
        dict(text="Met Rahul Mehta (Northwind Logistics).", person="Rahul Mehta", company="Northwind Logistics"),
    ])
    first = build(client, event_id).get_json()["conversations"][0]
    second = build(client, event_id).get_json()["conversations"][0]
    assert second["facts"]["note_ids"] == first["facts"]["note_ids"]
    assert rows(app, "SELECT COUNT(*) FROM conversations") == [(1,)]
    notes = client.get(f"/api/events/{event_id}/notes").get_json()["notes"]
    assert {n["conversation_id"] for n in notes} == {second["id"]}  # ids may be reused after a rebuild


def test_rebuild_is_refused_once_a_draft_exists(app, client, seeded, install_gemini, extraction_json):
    event_id, _ = run_pipeline(client, install_gemini, extraction_json, [
        dict(text="Met Rahul Mehta (Northwind Logistics).", person="Rahul Mehta", company="Northwind Logistics"),
    ])
    conversation = build(client, event_id).get_json()["conversations"][0]
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    conn.execute("INSERT INTO followup_drafts (conversation_id, body) VALUES (?, 'draft')", (conversation["id"],))
    conn.commit()
    conn.close()

    res = build(client, event_id)
    assert res.status_code == 409
    assert res.get_json()["error"]["code"] == 409
    assert rows(app, "SELECT COUNT(*) FROM conversations") == [(1,)]


def test_notes_without_extraction_are_reported_as_skipped(client, seeded, install_gemini, extraction_json):
    event_id, _ = run_pipeline(client, install_gemini, extraction_json, [
        dict(text="Met Rahul Mehta (Northwind Logistics).", person="Rahul Mehta", company="Northwind Logistics"),
    ])
    extra = client.post(f"/api/events/{event_id}/notes", json={"notes": ["Not yet extracted."]})
    extra_id = extra.get_json()["notes"][0]["id"]
    body = build(client, event_id).get_json()
    assert body["skipped_notes"] == [{"note_id": extra_id, "reason": "no extraction"}]


def test_build_needs_extraction_and_matching_first(client, seeded):
    event_id = client.post("/api/events", json={"name": "TechExpo"}).get_json()["id"]
    client.post(f"/api/events/{event_id}/notes", json={"notes": ["Met someone."]})
    assert build(client, event_id).status_code == 409


def test_list_and_get_endpoints_and_404s(client, seeded, install_gemini, extraction_json):
    event_id, _ = run_pipeline(client, install_gemini, extraction_json, [
        dict(text="Met Rahul Mehta (Northwind Logistics).", person="Rahul Mehta", company="Northwind Logistics"),
    ])
    built = build(client, event_id).get_json()["conversations"][0]

    listing = client.get(f"/api/events/{event_id}/conversations").get_json()
    assert listing["count"] == 1 and listing["conversations"][0]["id"] == built["id"]

    one = client.get(f"/api/conversations/{built['id']}")
    assert one.status_code == 200 and one.get_json()["facts"]["note_ids"] == built["facts"]["note_ids"]

    assert client.get("/api/conversations/999").status_code == 404
    assert client.get("/api/events/999/conversations").status_code == 404
    assert build(client, 999).status_code == 404