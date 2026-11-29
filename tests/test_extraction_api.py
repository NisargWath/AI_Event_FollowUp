import sqlite3

from backend.services.extraction_prompt import PROMPT_VERSION
from backend.services.gemini_client import (
    GeminiNotConfiguredError,
    GeminiRequestError,
    GeminiResponseError,
    GeminiTransientError,
)

NOTE = (
    "Met Rahul Mehta (Northwind Logistics) at booth. Wants fleet telematics demo "
    "for Pune depot. Promised to send demo slots by Friday."
)


def make_event(client):
    return client.post("/api/events", json={"name": "TechExpo"}).get_json()["id"]


def make_notes(client, texts, event_id=None):
    event_id = event_id or make_event(client)
    res = client.post(f"/api/events/{event_id}/notes", json={"notes": texts})
    return event_id, [n["id"] for n in res.get_json()["notes"]]


def extract(client, note_id, force=False):
    return client.post(f"/api/notes/{note_id}/extract" + ("?force=1" if force else ""))


def statuses(app):
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    try:
        return [r[0] for r in conn.execute("SELECT status FROM extracted_records ORDER BY id")]
    finally:
        conn.close()


def test_extract_note_stores_valid_record(client, install_gemini, extraction_json):
    fake = install_gemini([extraction_json()])
    _, (note_id,) = make_notes(client, [NOTE])
    res = extract(client, note_id)
    assert res.status_code == 200
    record = res.get_json()
    assert record["status"] == "valid"
    assert record["model_name"] == "fake-model"
    assert record["prompt_version"] == PROMPT_VERSION
    assert record["extraction"]["person_name"] == "Rahul Mehta"
    assert "raw_response" not in record
    assert len(fake.calls) == 1 and NOTE in fake.calls[0]


def test_get_extraction_returns_latest_record(client, install_gemini, extraction_json):
    install_gemini([extraction_json()])
    _, (note_id,) = make_notes(client, [NOTE])
    created = extract(client, note_id).get_json()
    res = client.get(f"/api/notes/{note_id}/extraction")
    assert res.status_code == 200
    assert res.get_json()["id"] == created["id"]


def test_get_extraction_404_when_none_exists(client):
    _, (note_id,) = make_notes(client, [NOTE])
    assert client.get(f"/api/notes/{note_id}/extraction").status_code == 404


def test_hallucinated_deadline_is_dropped_and_flagged(client, install_gemini, extraction_json):
    item = {
        "description": "send demo slots", "kind": "promised_to_customer",
        "deadline_phrase": "by 15 December", "evidence": "Promised to send demo slots",
    }
    install_gemini([extraction_json(action_items=[item])])
    _, (note_id,) = make_notes(client, [NOTE])
    extraction = extract(client, note_id).get_json()["extraction"]
    assert extraction["action_items"][0]["deadline_phrase"] is None
    assert extraction["needs_human_review"] is True


def test_malformed_json_is_retried_once_then_succeeds(client, install_gemini, extraction_json):
    fake = install_gemini(["{not json", extraction_json()])
    _, (note_id,) = make_notes(client, [NOTE])
    assert extract(client, note_id).status_code == 200
    assert len(fake.calls) == 2


def test_malformed_json_twice_stores_failed_record(app, client, install_gemini):
    fake = install_gemini(["{bad", "{still bad"])
    _, (note_id,) = make_notes(client, [NOTE])
    res = extract(client, note_id)
    assert res.status_code == 502
    assert res.get_json()["error"]["code"] == 502
    assert statuses(app) == ["failed"]
    assert len(fake.calls) == 2
    assert client.get(f"/api/notes/{note_id}/extraction").status_code == 404


def test_schema_violation_twice_stores_failed_record(app, client, install_gemini, extraction_json):
    install_gemini([extraction_json(follow_up="maybe")] * 2)
    _, (note_id,) = make_notes(client, [NOTE])
    assert extract(client, note_id).status_code == 502
    assert statuses(app) == ["failed"]


def test_empty_response_stores_failed_record(app, client, install_gemini):
    error = GeminiResponseError("Gemini returned an empty or blocked response.")
    install_gemini([error, error])
    _, (note_id,) = make_notes(client, [NOTE])
    res = extract(client, note_id)
    assert res.status_code == 502
    assert "empty" in res.get_json()["error"]["message"]
    assert statuses(app) == ["failed"]


def test_transient_failure_stores_failed_record(app, client, install_gemini):
    fake = install_gemini([GeminiTransientError("Gemini is unavailable after 3 attempts.")])
    _, (note_id,) = make_notes(client, [NOTE])
    assert extract(client, note_id).status_code == 502
    assert statuses(app) == ["failed"]
    assert len(fake.calls) == 1


def test_missing_api_key_returns_503_and_stores_nothing(app, client, install_gemini):
    install_gemini([GeminiNotConfiguredError("GEMINI_API_KEY is not set.")])
    _, (note_id,) = make_notes(client, [NOTE])
    assert extract(client, note_id).status_code == 503
    assert statuses(app) == []


def test_rejected_request_returns_502_and_stores_nothing(app, client, install_gemini):
    install_gemini([GeminiRequestError("ClientError: 404 NOT_FOUND")])
    _, (note_id,) = make_notes(client, [NOTE])
    res = extract(client, note_id)
    assert res.status_code == 502
    assert "rejected" in res.get_json()["error"]["message"]
    assert statuses(app) == []


def test_second_call_reuses_existing_record(client, install_gemini, extraction_json):
    fake = install_gemini([extraction_json()])  # a second Gemini call would raise IndexError
    _, (note_id,) = make_notes(client, [NOTE])
    first = extract(client, note_id).get_json()
    second = extract(client, note_id).get_json()
    assert second["id"] == first["id"]
    assert len(fake.calls) == 1


def test_force_creates_a_new_record(app, client, install_gemini, extraction_json):
    fake = install_gemini([extraction_json(), extraction_json()])
    _, (note_id,) = make_notes(client, [NOTE])
    first = extract(client, note_id).get_json()
    second = extract(client, note_id, force=True).get_json()
    assert second["id"] != first["id"]
    assert statuses(app) == ["valid", "valid"]
    assert len(fake.calls) == 2
    assert client.get(f"/api/notes/{note_id}/extraction").get_json()["id"] == second["id"]


def test_unknown_note_returns_404(client):
    assert extract(client, 999).status_code == 404


def minimal(extraction_json):
    return extraction_json(
        person_name=None, company_name=None, customer_requests=[], action_items=[], evidence=[]
    )


def test_event_batch_extracts_every_note(client, install_gemini, extraction_json):
    install_gemini([minimal(extraction_json)] * 3)
    event_id, _ = make_notes(client, ["note a", "note b", "note c"])
    res = client.post(f"/api/events/{event_id}/extract")
    body = res.get_json()
    assert res.status_code == 200
    assert body["valid"] == 3 and body["failed"] == 0 and body["stopped_early"] is False
    assert len(body["results"]) == 3


def test_event_batch_skips_already_extracted_notes(client, install_gemini, extraction_json):
    fake = install_gemini([minimal(extraction_json)] * 3)
    event_id, ids = make_notes(client, ["note a", "note b", "note c"])
    extract(client, ids[0])
    body = client.post(f"/api/events/{event_id}/extract").get_json()
    assert body["reused"] == 1 and body["valid"] == 2
    assert len(fake.calls) == 3


def test_event_batch_stops_early_on_transient_failure(client, install_gemini, extraction_json):
    fake = install_gemini(
        [minimal(extraction_json), GeminiTransientError("rate limited"), minimal(extraction_json)]
    )
    event_id, _ = make_notes(client, ["note a", "note b", "note c"])
    body = client.post(f"/api/events/{event_id}/extract").get_json()
    assert body["stopped_early"] is True
    assert body["valid"] == 1 and body["failed"] == 1 and body["skipped"] == 1
    assert len(fake.calls) == 2


def test_event_batch_unknown_event_returns_404(client):
    assert client.post("/api/events/999/extract").status_code == 404