import pytest


def make_event(client, **extra):
    res = client.post("/api/events", json={"name": "TechExpo", **extra})
    assert res.status_code == 201
    return res.get_json()["id"]


def post_notes(client, event_id, **body):
    return client.post(f"/api/events/{event_id}/notes", json=body)


def test_create_event(client):
    res = client.post(
        "/api/events",
        json={"name": " TechExpo India ", "event_date": "2026-09-10", "location": "Pune"},
    )
    assert res.status_code == 201
    body = res.get_json()
    assert body["name"] == "TechExpo India"
    assert body["event_date"] == "2026-09-10"
    assert body["location"] == "Pune"


def test_create_event_requires_name(client):
    assert client.post("/api/events", json={"location": "Pune"}).status_code == 400
    assert client.post("/api/events", json={"name": "   "}).status_code == 400


@pytest.mark.parametrize("bad_date", ["2026-13-45", "10/09/2026"])
def test_create_event_rejects_bad_date(client, bad_date):
    res = client.post("/api/events", json={"name": "X", "event_date": bad_date})
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == 400


def test_event_date_and_location_optional(client):
    body = client.post("/api/events", json={"name": "Quiet event"}).get_json()
    assert body["event_date"] is None and body["location"] is None


def test_add_single_note_keeps_raw_and_normalizes(client):
    eid = make_event(client)
    raw = "  Met   Rahul\r\nMehta  at booth  "
    res = post_notes(client, eid, notes=[raw])
    assert res.status_code == 201
    note = res.get_json()["notes"][0]
    assert note["raw_text"] == raw
    assert note["normalized_text"] == "Met Rahul\nMehta at booth"
    assert note["source_type"] == "typed"
    assert note["conversation_id"] is None


def test_text_with_separators_creates_multiple_notes(client):
    eid = make_event(client)
    res = post_notes(client, eid, text="Note one\n---\nNote two\n\n---\n\nNote three")
    body = res.get_json()
    assert res.status_code == 201
    assert body["count"] == 3
    assert [n["raw_text"] for n in body["notes"]] == ["Note one", "Note two", "Note three"]


def test_notes_list_input(client):
    eid = make_event(client)
    res = post_notes(client, eid, notes=["first", "second"])
    assert res.status_code == 201
    assert res.get_json()["count"] == 2


def test_text_and_notes_together_rejected(client):
    eid = make_event(client)
    assert post_notes(client, eid, text="a", notes=["b"]).status_code == 400


def test_missing_text_and_notes_rejected(client):
    eid = make_event(client)
    assert post_notes(client, eid).status_code == 400


def test_blank_note_rejects_whole_request(client):
    eid = make_event(client)
    res = post_notes(client, eid, notes=["Valid note", "   "])
    assert res.status_code == 400
    assert client.get(f"/api/events/{eid}/notes").get_json()["notes"] == []


def test_oversized_note_rejected(client):
    eid = make_event(client)
    assert post_notes(client, eid, notes=["x" * 20_001]).status_code == 400


def test_unknown_event_returns_404(client):
    assert post_notes(client, 999, text="hi").status_code == 404
    assert client.get("/api/events/999").status_code == 404
    assert client.get("/api/events/999/notes").status_code == 404


def test_list_notes_in_order(client):
    eid = make_event(client)
    post_notes(client, eid, notes=["first", "second", "third"])
    notes = client.get(f"/api/events/{eid}/notes").get_json()["notes"]
    assert [n["raw_text"] for n in notes] == ["first", "second", "third"]


def test_non_json_body_rejected(client):
    res = client.post("/api/events", data="not json", content_type="text/plain")
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == 400


def test_list_events_shows_note_count(client):
    first = make_event(client)
    make_event(client)
    post_notes(client, first, notes=["a", "b"])
    events = client.get("/api/events").get_json()["events"]
    assert [e["note_count"] for e in events] == [2, 0]