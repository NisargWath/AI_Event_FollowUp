"""Service-level: the whole draft pipeline on the 34 sample notes with a fake Gemini."""
import json
import re

import pytest
from sample_snapshot import populate_database

from backend.db import connect, init_db
from backend.errors import ApiError
from backend.services import conversation_service, matching_service
from backend.services.draft_builder import SKELETON, promise_phrase
from backend.services.draft_prompt import PROMPT_VERSION
from backend.services.draft_service import (
    DraftUnavailable,
    approve_draft,
    generate_draft,
    generate_event,
    get_draft,
    list_drafts,
    mark_draft_sent,
    reject_draft,
)
from backend.services.draft_verifier import verify_body
from backend.services.gemini_client import (
    GeminiNotConfiguredError,
    GeminiRequestError,
    GeminiResponseError,
    GeminiTransientError,
)

GATED = {6, 8, 9, 10, 11, 14, 16, 17, 19, 21}  # conversations that need human review
NO_FOLLOW_UP = {7, 15, 23}


def well_behaved(prompt: str) -> str:
    """A model that restates exactly the facts it was given."""
    block = prompt.split("<facts>\n")[1].split("\n</facts>")[0]
    paragraphs = []
    for line in block.splitlines():
        promise = re.match(r"(P\d+): (.+) \((?:deadline: (.+)|no deadline given)\)$", line)
        request = re.match(r"(R\d+): (.+)$", line)
        if promise:
            text = f"I will {promise_phrase(promise.group(2))}" + (f" by {promise.group(3)}" if promise.group(3) else "") + "."
            paragraphs.append({"text": text, "cites": [promise.group(1)]})
        elif request:
            paragraphs.append({"text": f"You asked about: {request.group(2)}.", "cites": [request.group(1)]})
    return json.dumps({"paragraphs": paragraphs})


class FakeGemini:
    """outcomes: 'ok' (a well-behaved answer), a JSON string, or an exception to raise. Empty means 'ok'."""

    model = "fake-model"

    def __init__(self, outcomes=None, strict=False):
        self.outcomes = list(outcomes or [])
        self.strict = strict
        self.prompts = []

    def generate_json(self, system_instruction, user_prompt, schema):
        self.prompts.append(user_prompt)
        if not self.outcomes:
            if self.strict:
                raise AssertionError("Gemini must not be called here")
            return well_behaved(user_prompt)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return well_behaved(user_prompt) if outcome == "ok" else outcome


def bad_body(text, cites):
    return json.dumps({"paragraphs": [{"text": text, "cites": cites}]})


@pytest.fixture
def conn(tmp_path):
    path = str(tmp_path / "drafts.db")
    init_db(path)
    c = connect(path)
    populate_database(c)
    for event_id in (1, 2):
        matching_service.match_event(c, event_id)
        conversation_service.build_event(c, event_id)
    yield c
    c.close()


def all_drafts(conn):
    return {d["conversation_id"]: d for e in (1, 2) for d in list_drafts(conn, e)}


def draft_everything(conn, gemini=None, **kwargs):
    gemini = gemini or FakeGemini()
    for event_id in (1, 2):
        generate_event(conn, event_id, gemini, **kwargs)
    return all_drafts(conn)


def test_conversation_ids_follow_the_documented_order(conn):
    first = conversation_service.list_conversations(conn, 1)
    assert [c["facts"]["note_ids"] for c in first][:3] == [[1], [2], [3, 9, 16]]
    assert [c["id"] for c in conversation_service.list_conversations(conn, 2)][0] == 14


def test_every_follow_up_conversation_gets_a_verified_draft(conn):
    gemini = FakeGemini()
    summaries = [generate_event(conn, e, gemini) for e in (1, 2)]
    assert sum(s["created"] for s in summaries) == 21
    assert sum(s["skipped_no_followup"] for s in summaries) == 3
    assert sum(s["fallback"] for s in summaries) == 0
    drafts = all_drafts(conn)
    assert set(drafts) == set(range(1, 25)) - NO_FOLLOW_UP
    assert len(gemini.prompts) == 20  # conversation 14 has nothing customer-facing: no model call
    for cid, draft in drafts.items():
        g = draft["grounding"]
        assert draft["status"] == "draft"
        assert g["method"] in ("gemini", "template"), cid
        event = "TechExpo India 2026" if cid <= 13 else "Industry Connect Summit 2026"
        if g["paragraphs"] != [{"text": SKELETON, "cites": []}]:
            assert verify_body(g["paragraphs"], g["facts"], event) == [], cid


def test_gated_drafts_are_the_ones_that_need_review(conn):
    drafts = draft_everything(conn)
    assert {cid for cid, d in drafts.items() if d["grounding"]["gated"]} == GATED
    assert drafts[6]["grounding"]["gate_reasons"]


def test_recipient_and_greeting(conn):
    drafts = draft_everything(conn)
    assert "Hi Dr. Joshi," in drafts[4]["body"]
    assert drafts[4]["grounding"]["recipient"]["email"] == "meera.joshi@orchidhealth.example"
    assert "Hi Sandy," in drafts[8]["body"]
    assert drafts[8]["grounding"]["recipient"]["contact_confirmed"] is False
    assert any("as written in the note" in w for w in drafts[8]["grounding"]["warnings"])
    assert "Hi Robert," in drafts[13]["body"]
    assert drafts[22]["grounding"]["recipient"]["email_missing"] is True


def test_conflicting_deadlines_are_withheld_from_the_email(conn):
    draft = draft_everything(conn)[6]
    body = draft["body"].lower()
    assert "monday" not in body and "thursday" not in body
    assert "I will send demo link." in draft["body"]
    assert draft["grounding"]["withheld"][0]["deadlines"] == ["Monday", "Thursday"]
    assert draft["grounding"]["rep_checklist"]["conflicts"]


def test_budgets_and_crm_values_never_reach_any_email(conn):
    drafts = draft_everything(conn)
    for cid, draft in drafts.items():
        text = draft["body"].lower()
        for forbidden in ("35k", "50k", "usd", "inr", "budget", "1200000", "1,200,000", "4200000"):
            assert forbidden not in text, (cid, forbidden)
    checklist = drafts[4]["grounding"]["rep_checklist"]
    assert checklist["crm_opportunities"][0]["name"] == "Lab scheduling system"
    assert checklist["crm_opportunities"][0]["value_amount"] == 1200000
    assert drafts[16]["grounding"]["rep_checklist"]["budget_statements"]


def test_internal_todos_stay_in_the_checklist(conn):
    draft = draft_everything(conn)[22]
    assert "ask tanvi" not in draft["body"].lower()
    descriptions = [t["description"] for t in draft["grounding"]["rep_checklist"]["internal_todos"]]
    assert "Ask Tanvi for her email" in descriptions


def test_relative_deadlines_are_flagged_in_the_checklist(conn):
    drafts = draft_everything(conn)
    assert "tomorrow" in drafts[12]["grounding"]["rep_checklist"]["relative_deadlines"][0]
    assert "this week" in drafts[13]["grounding"]["rep_checklist"]["relative_deadlines"][0]


def test_template_mode_never_calls_gemini(conn):
    gemini = FakeGemini(strict=True)
    drafts = draft_everything(conn, gemini, mode="template")
    assert len(drafts) == 21 and gemini.prompts == []
    assert {d["grounding"]["method"] for d in drafts.values()} == {"template"}
    assert all(d["grounding"]["model"] is None for d in drafts.values())


def test_a_violation_triggers_one_rewrite(conn):
    gemini = FakeGemini([bad_body("I will send the demo slots by 12 September.", ["P1"]), "ok"])
    draft = generate_draft(conn, 1, gemini)
    g = draft["grounding"]
    assert (g["method"], g["attempts"], g["final_violations"]) == ("gemini", 2, [])
    assert any("september" in v for v in g["first_attempt_violations"])
    assert "previous attempt broke these rules" in gemini.prompts[1]
    assert "september" not in draft["body"].lower()


def test_two_violations_fall_back_to_the_template(conn):
    invented = bad_body("I will send pricing and a discount by Tuesday.", ["P1"])
    gemini = FakeGemini([invented, invented])
    draft = generate_draft(conn, 1, gemini)
    g = draft["grounding"]
    assert (g["method"], g["attempts"]) == ("template_fallback", 2)
    assert g["final_violations"] and g["model"] == "fake-model"
    assert "I will send demo slots (Friday)." in draft["body"]
    assert "pricing" not in draft["body"].lower()


def test_invalid_json_twice_falls_back(conn):
    draft = generate_draft(conn, 1, FakeGemini(["{not json", "{still not"]))
    g = draft["grounding"]
    assert g["method"] == "template_fallback"
    assert "not a valid draft" in g["first_attempt_violations"][0]


def test_an_empty_response_counts_as_a_failed_attempt(conn):
    empty = GeminiResponseError("Gemini returned an empty or blocked response.")
    draft = generate_draft(conn, 1, FakeGemini([empty, "ok"]))
    assert draft["grounding"]["method"] == "gemini" and draft["grounding"]["attempts"] == 2


@pytest.mark.parametrize("error, status", [
    (GeminiNotConfiguredError("GEMINI_API_KEY is not set."), 503),
    (GeminiRequestError("ClientError: 404 NOT_FOUND"), 502),
    (GeminiTransientError("Gemini is unavailable after 3 attempts."), 502),
])
def test_gemini_infrastructure_errors_store_nothing(conn, error, status):
    with pytest.raises(ApiError) as exc:
        generate_draft(conn, 1, FakeGemini([error]))
    assert exc.value.status_code == status
    assert conn.execute("SELECT COUNT(*) FROM followup_drafts").fetchone()[0] == 0


def test_transient_failure_is_a_draft_unavailable_error(conn):
    with pytest.raises(DraftUnavailable):
        generate_draft(conn, 1, FakeGemini([GeminiTransientError("rate limited")]))


def test_the_batch_stops_early_when_gemini_is_rate_limited(conn):
    gemini = FakeGemini(["ok", GeminiTransientError("rate limited")])
    summary = generate_event(conn, 1, gemini)
    assert summary["stopped_early"] is True
    assert (summary["created"], summary["not_attempted"], summary["skipped_no_followup"]) == (1, 11, 1)
    assert len(gemini.prompts) == 2  # nothing was tried after the failure
    assert conn.execute("SELECT COUNT(*) FROM followup_drafts").fetchone()[0] == 1


def test_existing_drafts_are_reused_unless_forced(conn):
    generate_event(conn, 1, FakeGemini())
    again = generate_event(conn, 1, FakeGemini(strict=True))
    assert (again["reused"], again["created"]) == (12, 0)
    forced = generate_event(conn, 1, FakeGemini(), force=True)
    assert (forced["created"], forced["reused"]) == (12, 0)


def test_regenerating_keeps_the_draft_id_and_resets_a_rejected_draft(conn):
    first = generate_draft(conn, 1, FakeGemini())
    conn.execute("UPDATE followup_drafts SET status = 'rejected' WHERE id = ?", (first["id"],))
    conn.commit()
    again = generate_draft(conn, 1, FakeGemini())
    assert again["id"] == first["id"] and again["status"] == "draft"
    assert conn.execute("SELECT COUNT(*) FROM followup_drafts").fetchone()[0] == 1


@pytest.mark.parametrize("status", ["approved", "sent"])
def test_approved_and_sent_drafts_are_never_overwritten(conn, status):
    draft = generate_draft(conn, 1, FakeGemini())
    conn.execute("UPDATE followup_drafts SET status = ?, body = 'human edited' WHERE id = ?", (status, draft["id"]))
    conn.commit()
    with pytest.raises(ApiError) as exc:
        generate_draft(conn, 1, FakeGemini())
    assert exc.value.status_code == 409
    summary = generate_event(conn, 1, FakeGemini(), force=True)
    assert summary["skipped_protected"] == 1
    assert get_draft(conn, 1)["body"] == "human edited"


def test_no_draft_for_a_conversation_without_follow_up(conn):
    with pytest.raises(ApiError) as exc:
        generate_draft(conn, 7, FakeGemini())
    assert exc.value.status_code == 409


def test_a_conversation_without_customer_facts_gets_a_skeleton(conn):
    gemini = FakeGemini(strict=True)
    draft = generate_draft(conn, 14, gemini)
    assert gemini.prompts == []
    assert SKELETON in draft["body"]
    assert any("skeleton" in w for w in draft["grounding"]["warnings"])
    assert draft["grounding"]["rep_checklist"]["internal_todos"]


def test_grounding_records_how_the_draft_was_made(conn):
    g = generate_draft(conn, 1, FakeGemini())["grounding"]
    assert (g["prompt_version"], g["model"], g["method"]) == (PROMPT_VERSION, "fake-model", "gemini")
    assert g["facts"]["promises"][0]["id"] == "P1" and g["facts"]["requests"][0]["id"] == "R1"
    assert [p["cites"] for p in g["paragraphs"]] == [["P1"], ["R1"]]


def test_invalid_mode_and_unknown_ids(conn):
    with pytest.raises(ApiError) as exc:
        generate_draft(conn, 1, FakeGemini(), mode="magic")
    assert exc.value.status_code == 400
    for call in (
        lambda: generate_draft(conn, 99, FakeGemini()),
        lambda: get_draft(conn, 99),
        lambda: get_draft(conn, 1),  # exists, but no draft yet
        lambda: list_drafts(conn, 99),
        lambda: generate_event(conn, 99, FakeGemini()),
    ):
        with pytest.raises(ApiError) as e:
            call()
        assert e.value.status_code == 404


def test_batch_needs_conversations(conn):
    conn.execute("INSERT INTO event_sessions (id, name) VALUES (3, 'Empty event')")
    conn.commit()
    with pytest.raises(ApiError) as exc:
        generate_event(conn, 3, FakeGemini())
    assert exc.value.status_code == 409


def test_conversations_cannot_be_rebuilt_once_drafts_exist(conn):
    generate_draft(conn, 1, FakeGemini())
    with pytest.raises(ApiError) as exc:
        conversation_service.build_event(conn, 1)
    assert exc.value.status_code == 409


def test_draft_can_be_approved_and_audited(conn):
    draft = generate_draft(conn, 4, FakeGemini())

    approved = approve_draft(conn, 4, "Reviewed recipient and email content.")

    assert approved["status"] == "approved"

    decision = conn.execute(
        """
        SELECT * FROM review_decisions
        WHERE entity_type = 'draft' AND entity_id = ?
        ORDER BY id DESC LIMIT 1
        """,
        (draft["id"],),
    ).fetchone()

    assert decision["action"] == "approve"
    assert json.loads(decision["old_value"]) == {"status": "draft"}
    assert json.loads(decision["new_value"]) == {"status": "approved"}
    assert decision["note"] == "Reviewed recipient and email content."


def test_approval_is_blocked_when_review_is_required(conn):
    draft = generate_draft(conn, 6, FakeGemini())

    with pytest.raises(ApiError) as exc:
        approve_draft(conn, 6, "Attempt approval.")

    assert exc.value.status_code == 409
    assert "cannot be approved" in exc.value.message.lower()
    assert get_draft(conn, 6)["status"] == "draft"

    decisions = conn.execute(
        """
        SELECT COUNT(*) FROM review_decisions
        WHERE entity_type = 'draft' AND entity_id = ?
          AND action = 'approve'
        """,
        (draft["id"],),
    ).fetchone()[0]

    assert decisions == 0


def test_draft_can_be_rejected_and_audited(conn):
    draft = generate_draft(conn, 4, FakeGemini())

    rejected = reject_draft(conn, 4, "Recipient details need correction.")

    assert rejected["status"] == "rejected"

    decision = conn.execute(
        """
        SELECT * FROM review_decisions
        WHERE entity_type = 'draft' AND entity_id = ?
        ORDER BY id DESC LIMIT 1
        """,
        (draft["id"],),
    ).fetchone()

    assert decision["action"] == "reject"
    assert json.loads(decision["new_value"]) == {"status": "rejected"}


def test_approved_draft_can_be_marked_sent_without_sending_email(conn):
    draft = generate_draft(conn, 4, FakeGemini())
    approve_draft(conn, 4, "Approved after review.")

    sent = mark_draft_sent(conn, 4, "Sent manually by the reviewer.")

    assert sent["status"] == "sent"

    decision = conn.execute(
        """
        SELECT * FROM review_decisions
        WHERE entity_type = 'draft' AND entity_id = ?
        ORDER BY id DESC LIMIT 1
        """,
        (draft["id"],),
    ).fetchone()

    assert decision["action"] == "mark_sent"
    assert json.loads(decision["old_value"]) == {"status": "approved"}
    assert json.loads(decision["new_value"]) == {"status": "sent"}


def test_draft_transitions_require_notes_and_valid_status(conn):
    generate_draft(conn, 4, FakeGemini())

    with pytest.raises(ApiError) as exc:
        approve_draft(conn, 4, " ")

    assert exc.value.status_code == 400

    with pytest.raises(ApiError) as exc:
        mark_draft_sent(conn, 4, "Cannot send before approval.")

    assert exc.value.status_code == 409

    approve_draft(conn, 4, "Approved after review.")

    with pytest.raises(ApiError) as exc:
        reject_draft(conn, 4, "Cannot reject an approved draft.")

    assert exc.value.status_code == 409