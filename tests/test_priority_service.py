"""Service-level: the ranked queue on the 34 sample notes."""
import json

import pytest
from sample_snapshot import populate_database

from backend.db import connect, init_db
from backend.errors import ApiError
from backend.services import conversation_service, matching_service, priority_service

EVENT_ONE_ORDER = [1, 5, 3, 12, 13, 6, 2, 9, 4, 11, 8, 10]
EVENT_TWO_ORDER = [22, 20, 17, 18, 16, 14, 19, 24, 21]


@pytest.fixture
def conn(tmp_path):
    path = str(tmp_path / "queue.db")
    init_db(path)
    c = connect(path)
    populate_database(c)
    for event_id in (1, 2):
        matching_service.match_event(c, event_id)
        conversation_service.build_event(c, event_id)
    yield c
    c.close()


def insert_draft(conn, conversation_id, status="draft", method="gemini"):
    conn.execute(
        "INSERT INTO followup_drafts (conversation_id, subject, body, status, grounding_json) VALUES (?, 's', 'b', ?, ?)",
        (conversation_id, status, json.dumps({"method": method, "gated": False})),
    )
    conn.commit()


def test_event_one_is_ranked_by_score(conn):
    queue = priority_service.get_queue(conn, 1)
    assert [item["conversation_id"] for item in queue["queue"]] == EVENT_ONE_ORDER
    assert [item["rank"] for item in queue["queue"]] == list(range(1, 13))
    assert queue["queued"] == 12
    assert queue["tier_counts"] == {"high": 3, "medium": 6, "low": 3}


def test_event_two_is_ranked_and_ties_are_broken_by_conversation_id(conn):
    queue = priority_service.get_queue(conn, 2)
    assert [item["conversation_id"] for item in queue["queue"]] == EVENT_TWO_ORDER
    assert queue["tier_counts"] == {"high": 0, "medium": 1, "low": 8}


def test_conversations_without_follow_up_are_listed_but_not_queued(conn):
    queue = priority_service.get_queue(conn, 1)
    assert [n["conversation_id"] for n in queue["not_queued"]] == [7]
    assert "not queued" in queue["not_queued"][0]["reason"]
    assert [n["conversation_id"] for n in priority_service.get_queue(conn, 2)["not_queued"]] == [15, 23]


def test_every_item_explains_its_score(conn):
    for item in priority_service.get_queue(conn, 1)["queue"]:
        assert item["score"] == sum(f["points"] for f in item["factors"])
        assert item["reason"].startswith(item["tier"].capitalize())
    top = priority_service.get_queue(conn, 1)["queue"][0]
    assert any("Very keen" in f["reason"] for f in top["factors"])


def test_review_and_conflict_flags_do_not_change_the_rank(conn):
    items = {i["conversation_id"]: i for i in priority_service.get_queue(conn, 1)["queue"]}
    assert items[6]["has_conflict"] is True and items[6]["blocked_by_review"] is True
    assert items[8]["blocked_by_review"] is True and items[8]["written_name"] == "Sandy"
    assert items[8]["contact_name"] is None
    assert items[1]["blocked_by_review"] is False and items[1]["contact_name"] == "Rahul Mehta"
    assert items[6]["review_reasons"]


def test_draft_status_is_shown_and_does_not_change_the_priority(conn):
    before = {i["conversation_id"]: i["score"] for i in priority_service.get_queue(conn, 1)["queue"]}
    insert_draft(conn, 1, status="approved", method="template_fallback")
    after = priority_service.get_queue(conn, 1)
    item = next(i for i in after["queue"] if i["conversation_id"] == 1)
    assert item["draft"]["status"] == "approved" and item["draft"]["method"] == "template_fallback"
    assert next(i for i in after["queue"] if i["conversation_id"] == 5)["draft"] is None
    assert {i["conversation_id"]: i["score"] for i in after["queue"]} == before


def test_scores_are_written_to_existing_drafts_and_the_write_is_idempotent(conn):
    insert_draft(conn, 1)
    insert_draft(conn, 6)
    queue = priority_service.get_queue(conn, 1)
    scores = {i["conversation_id"]: (i["score"], i["reason"]) for i in queue["queue"]}
    rows = conn.execute("SELECT conversation_id, priority_score, priority_reason FROM followup_drafts").fetchall()
    assert {r["conversation_id"]: (r["priority_score"], r["priority_reason"]) for r in rows} == {
        1: scores[1], 6: scores[6]}
    priority_service.get_queue(conn, 1)
    again = conn.execute("SELECT conversation_id, priority_score, priority_reason FROM followup_drafts").fetchall()
    assert [tuple(r) for r in again] == [tuple(r) for r in rows]


def test_urgency_comes_from_the_latest_extraction(conn):
    before = priority_service.get_priority(conn, 1)["score"]
    record = conn.execute("SELECT id, extraction_json FROM extracted_records WHERE note_id = 1").fetchone()
    data = json.loads(record["extraction_json"])
    data["urgency"], data["urgency_evidence"] = None, None
    conn.execute("UPDATE extracted_records SET extraction_json = ? WHERE id = ?", (json.dumps(data), record["id"]))
    conn.commit()
    assert priority_service.get_priority(conn, 1)["score"] == before - 30


def test_a_single_conversation_priority_has_the_full_breakdown(conn):
    result = priority_service.get_priority(conn, 1)
    assert (result["conversation_id"], result["tier"], result["score"]) == (1, "high", 74)
    assert result["followup_required"] is True and len(result["factors"]) == 5
    skipped = priority_service.get_priority(conn, 7)
    assert (skipped["tier"], skipped["score"], skipped["followup_required"]) == ("none", 0, False)


def test_unknown_ids_return_404(conn):
    for call in (lambda: priority_service.get_queue(conn, 99), lambda: priority_service.get_priority(conn, 99)):
        with pytest.raises(ApiError) as exc:
            call()
        assert exc.value.status_code == 404


def test_an_event_without_conversations_has_an_empty_queue(conn):
    conn.execute("INSERT INTO event_sessions (id, name) VALUES (3, 'Empty')")
    conn.commit()
    queue = priority_service.get_queue(conn, 3)
    assert (queue["queued"], queue["queue"], queue["not_queued"]) == (0, [], [])