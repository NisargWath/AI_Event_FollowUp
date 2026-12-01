import json

import pytest
from sample_snapshot import sample_notes

from backend.config import BASE_DIR
from backend.services.conversation_builder import build_conversations
from backend.services.draft_builder import (
    CLOSING,
    SKELETON,
    assemble_email,
    greeting_name,
    promise_phrase,
    select_facts,
    template_paragraphs,
)
from backend.services.draft_verifier import verify_body

CRM = json.loads((BASE_DIR / "data" / "crm_seed.json").read_text(encoding="utf-8"))
CONVERSATIONS = build_conversations(sample_notes(CRM["accounts"], CRM["contacts"]))
EVENT = "TechExpo India 2026"


def conversation(note_id):
    return next(c for c in CONVERSATIONS if note_id in c["note_ids"])


def selected(note_id, event_date="2026-09-10"):
    return select_facts(conversation(note_id)["facts"], event_date)


# ---------- choosing the facts ----------

def test_a_promise_and_a_request_become_numbered_facts():
    sel = selected(1)
    assert [(p["id"], p["description"], p["deadline"]) for p in sel["promises"]] == [("P1", "send demo slots", "Friday")]
    assert [(r["id"], r["text"]) for r in sel["requests"]] == [("R1", "fleet telematics demo for Pune depot")]


def test_conflicting_deadlines_collapse_into_one_promise_without_a_deadline():
    sel = selected(6)
    assert len(sel["promises"]) == 1
    promise = sel["promises"][0]
    assert promise["deadline"] is None
    assert promise["withheld_deadlines"] == ["Monday", "Thursday"]
    assert promise["source_notes"] == [6, 13]
    assert sel["withheld"][0]["type"] == "deadline_conflict"
    assert "Monday" in sel["withheld"][0]["message"]


def test_internal_todos_and_budgets_stay_out_of_the_draft_facts():
    sel = selected(3)  # Anjali: internal to-do 'send proposal', budget 'for budget cycle'
    assert [p["description"] for p in sel["promises"]] == ["check with product and revert"]
    assert [t["description"] for t in sel["checklist"]["internal_todos"]] == ["send proposal"]
    assert sel["checklist"]["internal_todos"][0]["deadline_phrase"] == "before 20 Dec"
    assert sel["checklist"]["budget_statements"] == ["for budget cycle"]


def test_budget_conflicts_go_to_the_checklist_only():
    sel = selected(21)
    assert [p["description"] for p in sel["promises"]] == ["Will send quote"]
    assert len(sel["checklist"]["budget_statements"]) == 2
    assert len(sel["checklist"]["conflicts"]) == 1


def test_customer_requests_are_never_promises():
    sel = selected(4)
    assert [r["text"] for r in sel["requests"]] == ["wants pricing breakdown"]
    assert [p["description"] for p in sel["promises"]] == ["share proposal draft"]


def test_conversation_with_only_internal_todos_has_no_promises():
    sel = selected(27)
    assert sel["promises"] == []
    assert len(sel["checklist"]["internal_todos"]) == 3


@pytest.mark.parametrize("note_id, deadline", [(14, "tomorrow"), (15, "this week"), (1, "Friday")])
def test_relative_deadlines_are_flagged_for_the_rep(note_id, deadline):
    notes = selected(note_id)["checklist"]["relative_deadlines"]
    assert len(notes) == 1 and deadline in notes[0]


def test_absolute_deadlines_are_not_flagged():
    assert selected(5)["checklist"]["relative_deadlines"] == []


def test_the_event_date_is_named_in_the_relative_deadline_note():
    assert "2026-09-10" in selected(1)["checklist"]["relative_deadlines"][0]
    assert "event on" not in selected(1, event_date=None)["checklist"]["relative_deadlines"][0]


# ---------- names, phrases, assembly ----------

@pytest.mark.parametrize("contact, written, expected", [
    ("Dr. Meera Joshi", None, "Dr. Joshi"),
    ("Robert D'Souza", "Rob", "Robert"),
    (None, "Sandy", "Sandy"),
    (None, "Priya Shah", "Priya"),
    (None, "Dr Meera Joshi", "Dr. Joshi"),
    (None, None, None),
])
def test_greeting_name(contact, written, expected):
    assert greeting_name(contact, written) == expected


@pytest.mark.parametrize("description, phrase", [
    ("Will send quote", "send quote"),
    ("will send partnership terms", "send partnership terms"),
    ("Send demo link", "send demo link"),
    ("email integration docs", "email integration docs"),
])
def test_promise_phrase(description, phrase):
    assert promise_phrase(description) == phrase


def test_assemble_email_wraps_the_body_in_code_written_parts():
    subject, body = assemble_email(EVENT, "Priya", [{"text": "BODY ONE", "cites": []}, {"text": "BODY TWO", "cites": []}])
    assert subject == "Following up from TechExpo India 2026"
    lines = body.split("\n\n")
    assert lines[0] == "Hi Priya,"
    assert lines[1] == "It was good to speak with you at TechExpo India 2026."
    assert lines[2:4] == ["BODY ONE", "BODY TWO"]
    assert lines[4] == CLOSING
    assert lines[5] == "Best regards,\n[Your name]"


def test_assemble_email_without_a_name():
    assert assemble_email(EVENT, None, [{"text": "x", "cites": []}])[1].startswith("Hello,")


# ---------- the deterministic template ----------

def test_template_lists_requests_first_then_promises():
    paragraphs = template_paragraphs(selected(1))
    assert paragraphs[0] == {
        "text": "I noted the following from our conversation:\n- fleet telematics demo for Pune depot",
        "cites": ["R1"],
    }
    assert paragraphs[1] == {"text": "I will send demo slots (Friday).", "cites": ["P1"]}


def test_template_without_facts_is_a_skeleton():
    assert template_paragraphs(selected(19)) == [{"text": SKELETON, "cites": []}]


def test_template_passes_the_verifier_for_every_real_conversation():
    checked = 0
    for conv in CONVERSATIONS:
        if not conv["followup_required"]:
            continue
        sel = select_facts(conv["facts"])
        if not (sel["promises"] or sel["requests"]):
            continue
        assert verify_body(template_paragraphs(sel), sel, EVENT) == [], conv["note_ids"]
        checked += 1
    assert checked == 20  # 21 conversations need a follow-up; one has nothing customer-facing


def test_template_never_contains_budgets_or_internal_todos():
    forbidden = ["35k", "50k", "usd", "budget", "ask tanvi", "ping him", "send proposal"]
    for conv in CONVERSATIONS:
        if not conv["followup_required"]:
            continue
        text = "\n".join(p["text"] for p in template_paragraphs(select_facts(conv["facts"]))).lower()
        for word in forbidden:
            assert word not in text, (conv["note_ids"], word)