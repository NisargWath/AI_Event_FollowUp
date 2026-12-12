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


def note_text(person, company):
    text = f"Met {person}"
    if company:
        text += f" ({company})"
    return text + " about a demo."


def extraction_for(extraction_json, person, company):
    return extraction_json(
        person_name=person, company_name=company,
        customer_requests=[], action_items=[], evidence=[],
    )


def prepare(client, install_gemini, extraction_json, pairs, extracted=None):
    """One event with a note per (person, company) pair; the first `extracted` notes are extracted."""
    event_id = client.post("/api/events", json={"name": "TechExpo"}).get_json()["id"]
    note_ids = []
    for person, company in pairs:
        res = client.post(
            f"/api/events/{event_id}/notes", json={"notes": [note_text(person, company)]}
        )
        note_ids.append(res.get_json()["notes"][0]["id"])
    count = len(pairs) if extracted is None else extracted
    install_gemini([extraction_for(extraction_json, p, c) for p, c in pairs[:count]])
    for note_id in note_ids[:count]:
        assert client.post(f"/api/notes/{note_id}/extract").status_code == 200
    return event_id, note_ids


def test_match_requires_an_extraction(client, seeded, install_gemini, extraction_json):
    _, (note_id,) = prepare(
        client, install_gemini, extraction_json, [("Rahul Mehta", "Northwind Logistics")], extracted=0
    )
    assert client.post(f"/api/notes/{note_id}/match").status_code == 409


def test_exact_match_is_auto_matched_and_stored(app, client, seeded, install_gemini, extraction_json):
    _, (note_id,) = prepare(
        client, install_gemini, extraction_json, [("Rahul Mehta", "Northwind Logistics")]
    )
    res = client.post(f"/api/notes/{note_id}/match")
    body = res.get_json()
    assert res.status_code == 200
    assert body["status"] == "auto_matched"
    assert body["contact_id"] == 1 and body["contact_name"] == "Rahul Mehta"
    assert body["account_name"] == "Northwind Logistics Pvt Ltd"
    assert [c["contact_id"] for c in body["candidates"]] == [1, 2]
    assert rows(app, "SELECT status FROM crm_matches") == [("auto_matched",)]


def test_get_match_returns_the_stored_decision(client, seeded, install_gemini, extraction_json):
    _, (note_id,) = prepare(
        client, install_gemini, extraction_json, [("Rahul Mehta", "Northwind Logistics")]
    )
    assert client.get(f"/api/notes/{note_id}/match").status_code == 404  # not matched yet
    created = client.post(f"/api/notes/{note_id}/match").get_json()
    res = client.get(f"/api/notes/{note_id}/match")
    assert res.status_code == 200
    assert res.get_json()["id"] == created["id"]


def test_ambiguous_name_needs_review_without_picking_a_contact(client, seeded, install_gemini, extraction_json):
    _, (note_id,) = prepare(client, install_gemini, extraction_json, [("Rahul Mehta", None)])
    body = client.post(f"/api/notes/{note_id}/match").get_json()
    assert body["status"] == "needs_review"
    assert body["contact_id"] is None
    assert sorted(c["contact_id"] for c in body["candidates"]) == [1, 2]
    assert body["decision_reason"]


def test_unknown_person_is_no_match_but_keeps_the_account(client, seeded, install_gemini, extraction_json):
    _, (note_id,) = prepare(
        client, install_gemini, extraction_json, [("Ankit Sharma", "Tessera Telecom")]
    )
    body = client.post(f"/api/notes/{note_id}/match").get_json()
    assert body["status"] == "no_match"
    assert body["contact_id"] is None
    assert body["account_id"] == 9 and body["account_name"] == "Tessera Telecom"
    assert body["candidates"] == []


def test_rematching_replaces_the_previous_decision(app, client, seeded, install_gemini, extraction_json):
    _, (note_id,) = prepare(
        client, install_gemini, extraction_json, [("Rahul Mehta", "Northwind Logistics")]
    )
    first = client.post(f"/api/notes/{note_id}/match").get_json()
    second = client.post(f"/api/notes/{note_id}/match").get_json()
    assert second["status"] == first["status"]
    assert rows(app, "SELECT COUNT(*) FROM crm_matches") == [(1,)]


def test_confirmed_match_is_never_overwritten(app, client, seeded, install_gemini, extraction_json):
    _, (note_id,) = prepare(
        client, install_gemini, extraction_json, [("Rahul Mehta", "Northwind Logistics")]
    )
    created = client.post(f"/api/notes/{note_id}/match").get_json()

    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    conn.execute(
        "UPDATE crm_matches SET status = 'confirmed', contact_id = 2 WHERE id = ?", (created["id"],)
    )
    conn.commit()
    conn.close()

    again = client.post(f"/api/notes/{note_id}/match").get_json()
    assert again["status"] == "confirmed"
    assert again["contact_id"] == 2
    assert again["id"] == created["id"]
    assert rows(app, "SELECT COUNT(*) FROM crm_matches") == [(1,)]


def test_new_extraction_needs_a_new_match(app, client, seeded, install_gemini, extraction_json):
    _, (note_id,) = prepare(
        client, install_gemini, extraction_json, [("Rahul Mehta", "Northwind Logistics")]
    )
    client.post(f"/api/notes/{note_id}/match")

    install_gemini([extraction_for(extraction_json, "Rahul Mehta", "Northwind Logistics")])
    assert client.post(f"/api/notes/{note_id}/extract?force=1").status_code == 200

    assert client.get(f"/api/notes/{note_id}/match").status_code == 404  # new extraction, not matched yet
    assert client.post(f"/api/notes/{note_id}/match").status_code == 200
    assert client.get(f"/api/notes/{note_id}/match").status_code == 200
    assert rows(app, "SELECT COUNT(*) FROM crm_matches") == [(2,)]  # one per extraction record


def test_event_batch_counts_and_skips_notes_without_extraction(client, seeded, install_gemini, extraction_json):
    pairs = [("Rahul Mehta", "Northwind Logistics"), ("Sandy", None), ("Dinesh Pawar", "Zenith Cloud")]
    event_id, _ = prepare(client, install_gemini, extraction_json, pairs, extracted=2)
    body = client.post(f"/api/events/{event_id}/match").get_json()
    assert body["auto_matched"] == 1
    assert body["needs_review"] == 1
    assert body["no_match"] == 0
    assert body["skipped_no_extraction"] == 1
    assert [r["status"] for r in body["results"]] == ["auto_matched", "needs_review", "skipped_no_extraction"]


def test_unknown_note_and_event_return_404(client, seeded):
    assert client.post("/api/notes/999/match").status_code == 404
    assert client.get("/api/notes/999/match").status_code == 404
    assert client.post("/api/events/999/match").status_code == 404


@pytest.mark.parametrize(
    "person, company, method",
    [("Rob", "HelioGrid", "alias"), ("Preya Shaw", "Northwnd", "fuzzy")],
)
def test_all_match_methods_can_be_stored(client, seeded, install_gemini, extraction_json, person, company, method):
    _, (note_id,) = prepare(client, install_gemini, extraction_json, [(person, company)])
    body = client.post(f"/api/notes/{note_id}/match").get_json()
    assert body["match_method"] == method


def test_search_contacts_by_name(client, seeded):
    response = client.get("/api/crm/contacts?q=priya")

    assert response.status_code == 200
    body = response.get_json()

    assert body["count"] == 2
    names = {contact["contact_name"] for contact in body["contacts"]}
    assert names == {"Priya Shah", "Priya Sheth"}


def test_search_contacts_by_email(client, seeded):
    response = client.get(
        "/api/crm/contacts?q=priya.shah@northwind-logistics.example"
    )

    assert response.status_code == 200
    body = response.get_json()

    assert body["count"] == 1
    contact = body["contacts"][0]

    assert contact["contact_name"] == "Priya Shah"
    assert contact["email"] == "priya.shah@northwind-logistics.example"


def test_search_contacts_by_company(client, seeded):
    response = client.get("/api/crm/contacts?q=northwind")

    assert response.status_code == 200
    body = response.get_json()

    assert body["count"] == 3
    assert all(
        contact["account_name"] == "Northwind Logistics Pvt Ltd"
        for contact in body["contacts"]
    )


def test_search_handles_duplicate_contact_names(client, seeded):
    response = client.get("/api/crm/contacts?q=rahul mehta")

    assert response.status_code == 200
    body = response.get_json()

    assert body["count"] == 2

    companies = {
        contact["account_name"]
        for contact in body["contacts"]
    }

    assert companies == {
        "Northwind Logistics Pvt Ltd",
        "Cobalt Fintech Solutions",
    }


def test_search_returns_empty_results_for_unknown_contact(client, seeded):
    response = client.get("/api/crm/contacts?q=nonexistentperson")

    assert response.status_code == 200
    body = response.get_json()

    assert body["count"] == 0
    assert body["contacts"] == []