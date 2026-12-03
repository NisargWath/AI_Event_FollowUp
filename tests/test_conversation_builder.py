import json

from sample_snapshot import sample_notes

from backend.config import BASE_DIR
from backend.services.conversation_builder import build_conversations

CRM = json.loads((BASE_DIR / "data" / "crm_seed.json").read_text(encoding="utf-8"))
LABELS = json.loads((BASE_DIR / "eval" / "expected_labels.json").read_text(encoding="utf-8"))["conversations"]
SAMPLE = build_conversations(sample_notes(CRM["accounts"], CRM["contacts"]))


def of_note(conversations, note_id):
    return next(c for c in conversations if note_id in c["note_ids"])


# ---------- regression: the 34 sample notes ----------

def test_sample_notes_form_the_24_labeled_conversations():
    built = {frozenset(f"N{n:02d}" for n in c["note_ids"]) for c in SAMPLE}
    expected = {frozenset(c["notes"]) for c in LABELS.values()}
    assert built == expected
    assert len(SAMPLE) == 24


def test_conversation_flags_match_the_labels():
    by_notes = {frozenset(c["notes"]): c for c in LABELS.values()}
    wrong = []
    for conv in SAMPLE:
        label = by_notes[frozenset(f"N{n:02d}" for n in conv["note_ids"])]
        got = (conv["followup_required"], conv["has_conflict"], conv["needs_human_review"])
        want = (label["followup_required"], label["has_conflict"], label["needs_human_review"])
        if got != want:
            wrong.append((conv["note_ids"], got, want))
    assert wrong == []


def test_every_note_belongs_to_exactly_one_conversation():
    ids = [n for c in SAMPLE for n in c["note_ids"]]
    assert sorted(ids) == list(range(1, 35))


def test_weak_notes_are_resolved_by_context_and_recorded():
    assert of_note(SAMPLE, 9)["facts"]["attached_by_context"] == [9]
    assert of_note(SAMPLE, 13)["facts"]["attached_by_context"] == [13, 18]
    assert of_note(SAMPLE, 33)["facts"]["attached_by_context"] == [33]
    assert of_note(SAMPLE, 9)["contact_id"] == 7


def test_weak_notes_with_overlapping_candidates_are_not_merged():
    assert of_note(SAMPLE, 10)["note_ids"] == [10]
    assert of_note(SAMPLE, 12)["note_ids"] == [12]


def test_contact_and_account_ids():
    anjali = of_note(SAMPLE, 3)
    assert (anjali["contact_id"], anjali["account_id"]) == (7, 2)
    amit = of_note(SAMPLE, 30)
    assert (amit["contact_id"], amit["account_id"]) == (26, None)
    unknown_at_tessera = of_note(SAMPLE, 24)
    assert (unknown_at_tessera["contact_id"], unknown_at_tessera["account_id"]) == (None, 9)


def test_same_name_contacts_stay_in_separate_conversations_across_events():
    assert of_note(SAMPLE, 1)["note_ids"] == [1]
    assert of_note(SAMPLE, 19)["note_ids"] == [19]


def test_merged_facts_keep_source_notes():
    conv = of_note(SAMPLE, 6)
    assert conv["facts"]["action_items"][0]["source_notes"] == [6]
    assert {a["source_notes"][0] for a in conv["facts"]["action_items"]} == {6, 13}  # kept apart: deadlines differ
    assert conv["facts"]["conflicts"][0]["type"] == "deadline_mismatch"


# ---------- rules on small synthetic cases ----------

def make_note(note_id, event_id=1, status="auto_matched", contact_id=1, account_id=1,
              candidates=None, reason="ok", **extraction):
    ext = {
        "person_name": "P", "company_name": None, "conversation_topic": None, "follow_up": "yes",
        "needs_human_review": False, "review_reasons": [], "action_items": [],
        "customer_requests": [], "budget_statements": [],
    }
    ext.update(extraction)
    return {
        "note_id": note_id, "event_id": event_id, "extraction": ext,
        "match": {
            "status": status, "contact_id": contact_id, "account_id": account_id, "confidence": 1.0,
            "decision_reason": reason, "candidates": candidates or [],
        },
    }


def weak(note_id, candidates, event_id=1, status="needs_review", **extraction):
    return make_note(note_id, event_id, status, None, None, candidates, "Needs review: test", **extraction)


def cand(contact_id, company_factor=1.0, name_score=0.75):
    return {"contact_id": contact_id, "company_factor": company_factor, "name_score": name_score}


def action(description, kind="promised_to_customer", deadline=None):
    return {"description": description, "kind": kind, "deadline_phrase": deadline, "evidence": description}


def test_same_contact_same_event_is_one_conversation():
    convs = build_conversations([make_note(1), make_note(2)])
    assert [c["note_ids"] for c in convs] == [[1, 2]]


def test_same_contact_in_different_events_is_two_conversations():
    convs = build_conversations([make_note(1, event_id=1), make_note(2, event_id=2)])
    assert [(c["event_id"], c["note_ids"]) for c in convs] == [(1, [1]), (2, [2])]


def test_confirmed_notes_count_as_confident():
    convs = build_conversations([make_note(1), make_note(2, status="confirmed")])
    assert [c["note_ids"] for c in convs] == [[1, 2]]


def test_weak_note_joins_the_one_confident_candidate():
    convs = build_conversations([make_note(1, contact_id=7), weak(2, [cand(7)])])
    assert [c["note_ids"] for c in convs] == [[1, 2]]
    assert convs[0]["facts"]["attached_by_context"] == [2]
    assert convs[0]["needs_human_review"] is False


def test_weak_note_with_two_confident_candidates_is_not_attached():
    notes = [make_note(1, contact_id=1), make_note(2, contact_id=2), weak(3, [cand(1), cand(2)])]
    convs = build_conversations(notes)
    assert sorted(c["note_ids"] for c in convs) == [[1], [2], [3]]


def test_weak_note_with_conflicting_company_is_not_attached():
    convs = build_conversations([make_note(1, contact_id=7), weak(2, [cand(7, company_factor=0.35)])])
    assert sorted(c["note_ids"] for c in convs) == [[1], [2]]


def test_weak_note_with_exact_name_at_another_company_is_not_attached():
    convs = build_conversations([
        make_note(1, contact_id=7),
        weak(2, [cand(7), cand(9, company_factor=0.35, name_score=1.0)]),
    ])
    assert sorted(c["note_ids"] for c in convs) == [[1], [2]]


def test_weak_note_never_attaches_across_events():
    convs = build_conversations([make_note(1, event_id=1, contact_id=7), weak(2, [cand(7)], event_id=2)])
    assert sorted(c["note_ids"] for c in convs) == [[1], [2]]


def test_identical_unresolved_notes_are_grouped_but_different_ones_are_not():
    same = build_conversations([
        weak(1, [cand(5), cand(27)], person_name="Sandy"),
        weak(2, [cand(5), cand(27)], person_name="Sandy"),
    ])
    assert [c["note_ids"] for c in same] == [[1, 2]]
    assert same[0]["contact_id"] is None and same[0]["needs_human_review"] is True

    different = build_conversations([
        weak(1, [cand(5), cand(27)], person_name="Sandy"),
        weak(2, [cand(5)], person_name="Sandeep K"),
    ])
    assert len(different) == 2


def test_no_match_note_gets_its_own_conversation_with_the_account():
    note = make_note(1, status="no_match", contact_id=None, account_id=9, reason="No CRM contact matches.")
    conv = build_conversations([note])[0]
    assert (conv["contact_id"], conv["account_id"]) == (None, 9)
    assert conv["needs_human_review"] is True
    assert conv["facts"]["review_reasons"] == ["note 1: No CRM contact matches."]


def test_follow_up_aggregation():
    yes_unclear = build_conversations([make_note(1), make_note(2, follow_up="unclear")])[0]
    assert yes_unclear["facts"]["follow_up"] == "yes" and yes_unclear["followup_required"] is True

    no_only = build_conversations([make_note(1, follow_up="no")])[0]
    assert no_only["followup_required"] is False and no_only["needs_human_review"] is False

    mixed = build_conversations([make_note(1), make_note(2, follow_up="no")])[0]
    assert mixed["facts"]["follow_up"] == "conflict"
    assert mixed["has_conflict"] is True and mixed["followup_required"] is True

    unclear = build_conversations([make_note(1, follow_up="unclear")])[0]
    assert unclear["followup_required"] is True and unclear["needs_human_review"] is True
    assert any("unclear" in r for r in unclear["facts"]["review_reasons"])


def test_follow_up_unclear_warning_is_dropped_when_another_note_decides():
    warning = "verification: follow-up status is unclear"
    decided = build_conversations([
        make_note(1),
        make_note(2, follow_up="unclear", needs_human_review=True, review_reasons=[warning]),
    ])[0]
    assert decided["needs_human_review"] is False

    undecided = build_conversations([
        make_note(1, follow_up="unclear", needs_human_review=True, review_reasons=[warning]),
    ])[0]
    assert f"note 1: {warning}" in undecided["facts"]["review_reasons"]


def test_actions_are_deduplicated_and_a_promise_wins():
    convs = build_conversations([
        make_note(1, action_items=[action("Send demo link", kind="internal_todo")]),
        make_note(2, action_items=[action("Send the demo link to Ishaan", deadline="Friday")]),
    ])
    items = convs[0]["facts"]["action_items"]
    assert len(items) == 1
    assert items[0]["kind"] == "promised_to_customer"
    assert items[0]["deadline_phrase"] == "Friday"
    assert items[0]["source_notes"] == [1, 2]
    assert [e["note_id"] for e in items[0]["evidence"]] == [1, 2]


def test_actions_with_different_deadlines_stay_separate_and_conflict():
    convs = build_conversations([
        make_note(1, action_items=[action("Send demo link", deadline="Monday")]),
        make_note(2, action_items=[action("Send demo link", deadline="Thursday")]),
    ])
    assert len(convs[0]["facts"]["action_items"]) == 2
    assert convs[0]["has_conflict"] is True and convs[0]["needs_human_review"] is True


def test_requests_and_budgets_are_deduplicated():
    request = {"text": "wants a demo", "evidence": "wants a demo"}
    convs = build_conversations([
        make_note(1, customer_requests=[request], budget_statements=["budget approved"]),
        make_note(2, customer_requests=[request], budget_statements=["Budget approved"]),
    ])
    facts = convs[0]["facts"]
    assert len(facts["customer_requests"]) == 1 and facts["customer_requests"][0]["source_notes"] == [1, 2]
    assert len(facts["budget_statements"]) == 1 and facts["budget_statements"][0]["source_notes"] == [1, 2]


def test_extractor_flag_without_reasons_still_needs_review():
    conv = build_conversations([make_note(1, needs_human_review=True, review_reasons=[])])[0]
    assert conv["needs_human_review"] is True
    assert "flagged for review by the extractor" in conv["facts"]["review_reasons"][0]


def test_topic_is_the_first_non_empty_one():
    convs = build_conversations([
        make_note(1), make_note(2, conversation_topic="demo"), make_note(3, conversation_topic="pricing"),
    ])
    assert convs[0]["topic"] == "demo"


def test_account_comes_from_the_first_confident_note_that_has_one():
    convs = build_conversations([make_note(1, account_id=None), make_note(2, account_id=4)])
    assert convs[0]["account_id"] == 4


def test_conversations_are_ordered_by_event_then_first_note():
    convs = build_conversations([
        make_note(5, event_id=2, contact_id=3), make_note(2, event_id=1, contact_id=2),
        make_note(1, event_id=1, contact_id=1),
    ])
    assert [(c["event_id"], c["note_ids"]) for c in convs] == [(1, [1]), (1, [2]), (2, [5])]


def test_confirmed_new_contact_is_not_flagged_as_unresolved():
    note = make_note(
        1,
        status="confirmed",
        contact_id=None,
        account_id=9,
        person_name="Sandy",
        company_name="Northwind Logistics",
    )

    note["match"]["resolution"] = {
        "type": "new_contact",
        "name": "Sandy",
        "company": "Northwind Logistics",
        "email": "sandy@example.com",
    }

    conv = build_conversations([note])[0]

    assert conv["contact_id"] is None
    assert conv["account_id"] == 9
    assert conv["needs_human_review"] is False
    assert conv["facts"]["review_reasons"] == []
    assert conv["facts"]["person_resolution"]["name"] == "Sandy"


def test_same_confirmed_new_contact_is_grouped():
    notes = []

    for note_id in (1, 2):
        note = make_note(
            note_id,
            status="confirmed",
            contact_id=None,
            account_id=9,
            person_name="Sandy",
            company_name="Northwind Logistics",
        )
        note["match"]["resolution"] = {
            "type": "new_contact",
            "name": "Sandy",
            "company": "Northwind Logistics",
            "email": None,
        }
        notes.append(note)

    convs = build_conversations(notes)

    assert len(convs) == 1
    assert convs[0]["note_ids"] == [1, 2]
    assert convs[0]["needs_human_review"] is False


def test_confirmed_new_contacts_at_different_companies_stay_separate():
    notes = []

    for note_id, company in (
        (1, "Northwind Logistics"),
        (2, "Tessera Telecom"),
    ):
        note = make_note(
            note_id,
            status="confirmed",
            contact_id=None,
            account_id=None,
            person_name="Sandy",
            company_name=company,
        )
        note["match"]["resolution"] = {
            "type": "new_contact",
            "name": "Sandy",
            "company": company,
            "email": None,
        }
        notes.append(note)

    convs = build_conversations(notes)

    assert len(convs) == 2
    assert sorted(c["note_ids"] for c in convs) == [[1], [2]]
