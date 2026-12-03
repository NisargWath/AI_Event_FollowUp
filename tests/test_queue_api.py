import pytest

from backend import seed

ADITI = dict(
    text="Aditi Nair (Cobalt Fintech) asked about the fraud API. Said I'd email integration docs.",
    person="Aditi Nair", company="Cobalt Fintech",
    actions=[{"description": "email integration docs", "kind": "promised_to_customer",
              "deadline_phrase": None, "evidence": "email integration docs"}],
    requests=[{"text": "fraud API", "evidence": "fraud API"}],
)
ADITI_URGENT = dict(
    ADITI, text=ADITI["text"] + " Hot lead!!", urgency="high", urgency_evidence="Hot lead!!",
)
RAHUL = dict(
    text="Met Rahul Mehta (Northwind Logistics). Wants fleet telematics demo. Promised to send demo slots by Friday.",
    person="Rahul Mehta", company="Northwind Logistics",
    actions=[{"description": "send demo slots", "kind": "promised_to_customer",
              "deadline_phrase": "Friday", "evidence": "Promised to send demo slots by Friday"}],
    requests=[{"text": "fleet telematics demo", "evidence": "fleet telematics demo"}],
)
KAVI = dict(
    text="Kavi from Saffron Retail - no need to follow up.", person="Kavi", company="Saffron Retail",
    follow_up="no", follow_up_evidence="no need to follow up",
)


@pytest.fixture
def seeded(app):
    seed.run(app.config["DATABASE_PATH"])


def make_conversations(client, install_gemini, extraction_json, specs):
    event_id = client.post("/api/events", json={"name": "TechExpo"}).get_json()["id"]
    install_gemini([
        extraction_json(
            person_name=s["person"], company_name=s["company"], evidence=[],
            action_items=s.get("actions", []), customer_requests=s.get("requests", []),
            follow_up=s.get("follow_up", "yes"), follow_up_evidence=s.get("follow_up_evidence"),
            urgency=s.get("urgency"), urgency_evidence=s.get("urgency_evidence"),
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
    by_person = {c["contact_name"]: c["id"] for c in built.get_json()["conversations"]}
    return event_id, by_person


def test_the_queue_is_ranked_and_lists_what_is_not_queued(client, seeded, install_gemini, extraction_json):
    event_id, ids = make_conversations(client, install_gemini, extraction_json, [ADITI, RAHUL, KAVI])
    res = client.get(f"/api/events/{event_id}/queue")
    body = res.get_json()
    assert res.status_code == 200
    assert [i["conversation_id"] for i in body["queue"]] == [ids["Rahul Mehta"], ids["Aditi Nair"]]
    assert [(i["rank"], i["score"], i["tier"]) for i in body["queue"]] == [(1, 44, "medium"), (2, 34, "medium")]
    assert body["queued"] == 2 and body["tier_counts"] == {"high": 0, "medium": 2, "low": 0}
    assert [n["conversation_id"] for n in body["not_queued"]] == [ids["Kavita Menon"]]
    assert all(i["reason"] and i["factors"] for i in body["queue"])


def test_an_explicit_urgency_moves_a_conversation_up(client, seeded, install_gemini, extraction_json):
    event_id, ids = make_conversations(client, install_gemini, extraction_json, [RAHUL, ADITI_URGENT])
    body = client.get(f"/api/events/{event_id}/queue").get_json()
    assert [i["conversation_id"] for i in body["queue"]] == [ids["Aditi Nair"], ids["Rahul Mehta"]]
    top = body["queue"][0]
    assert (top["score"], top["tier"]) == (64, "high")
    assert any("Hot lead!!" in f["reason"] for f in top["factors"])


def test_the_queue_shows_drafts_and_stores_their_scores(client, seeded, install_gemini, extraction_json):
    event_id, ids = make_conversations(client, install_gemini, extraction_json, [RAHUL, ADITI])
    draft = client.post(f"/api/conversations/{ids['Rahul Mehta']}/draft?mode=template")
    assert draft.status_code == 200
    assert draft.get_json()["priority_score"] is None

    body = client.get(f"/api/events/{event_id}/queue").get_json()
    rahul = next(i for i in body["queue"] if i["conversation_id"] == ids["Rahul Mehta"])
    aditi = next(i for i in body["queue"] if i["conversation_id"] == ids["Aditi Nair"])
    assert rahul["draft"]["status"] == "draft" and rahul["draft"]["method"] == "template"
    assert aditi["draft"] is None

    stored = client.get(f"/api/conversations/{ids['Rahul Mehta']}/draft").get_json()
    assert stored["priority_score"] == rahul["score"] == 44
    assert stored["priority_reason"] == rahul["reason"]


def test_a_single_conversation_priority_has_the_breakdown(client, seeded, install_gemini, extraction_json):
    _, ids = make_conversations(client, install_gemini, extraction_json, [RAHUL, KAVI])
    res = client.get(f"/api/conversations/{ids['Rahul Mehta']}/priority")
    body = res.get_json()
    assert res.status_code == 200
    assert (body["score"], body["tier"], body["followup_required"]) == (44, "medium", True)
    assert body["score"] == sum(f["points"] for f in body["factors"])
    skipped = client.get(f"/api/conversations/{ids['Kavita Menon']}/priority").get_json()
    assert (skipped["tier"], skipped["followup_required"]) == ("none", False)


def test_unknown_ids_return_404(client, seeded):
    assert client.get("/api/events/999/queue").status_code == 404
    assert client.get("/api/conversations/999/priority").status_code == 404


def test_an_event_without_conversations_has_an_empty_queue(client, seeded):
    event_id = client.post("/api/events", json={"name": "Empty"}).get_json()["id"]
    res = client.get(f"/api/events/{event_id}/queue")
    assert res.status_code == 200
    assert (res.get_json()["queued"], res.get_json()["queue"]) == (0, [])