import copy
import itertools
import json

import pytest
from sample_snapshot import sample_notes

from backend.config import BASE_DIR
from backend.services.conversation_builder import build_conversations
from backend.services.priority_rules import (
    HIGH_AT,
    MEDIUM_AT,
    best_open_stage,
    classify_deadline,
    score_conversation,
    tier_of,
)


def action(description, kind="promised_to_customer", deadline=None, notes=(1,)):
    return {"description": description, "kind": kind, "deadline_phrase": deadline,
            "source_notes": list(notes), "evidence": []}


def request(text):
    return {"text": text, "source_notes": [1], "evidence": []}


def facts(actions=(), requests=(), budgets=()):
    return {
        "action_items": list(actions), "customer_requests": list(requests),
        "budget_statements": [{"text": b, "source_notes": [1]} for b in budgets], "conflicts": [],
    }


def score(f, urgencies=(), opportunities=(), followup=True):
    return score_conversation(f, followup, list(urgencies), list(opportunities))


def total(f, **kwargs):
    return score(f, **kwargs)["score"]


# ---------- classification and tiers ----------

@pytest.mark.parametrize("phrase, kind", [
    ("Friday", "imminent"), ("tomorrow", "imminent"), ("this week", "imminent"),
    ("end of week", "imminent"), ("next week", "imminent"), ("by Monday", "imminent"),
    ("15 Dec", "dated"), ("before 20 Dec", "dated"), ("5 December", "dated"), ("12/10", "dated"),
    ("next quarter", "far"), ("next month", "far"), ("end of the year", "far"), ("sometime", "far"),
    (None, None), ("", None),
])
def test_classify_deadline(phrase, kind):
    assert classify_deadline(phrase) == kind


@pytest.mark.parametrize("value, followup, tier", [
    (49, True, "medium"), (50, True, "high"), (24, True, "low"), (25, True, "medium"),
    (-10, True, "low"), (80, False, "none"),
])
def test_tier_boundaries(value, followup, tier):
    assert tier_of(value, followup) == tier
    assert (HIGH_AT, MEDIUM_AT) == (50, 25)


def test_no_follow_up_is_not_queued():
    result = score(facts([action("send demo")]), followup=False)
    assert (result["score"], result["tier"], result["factors"]) == (0, "none", [])
    assert "not queued" in result["reason"]


# ---------- the signals ----------

def test_explicit_urgency_counts_only_with_a_quote_and_the_strongest_wins():
    f = facts([action("send demo")])
    base = total(f)
    high = {"note_id": 1, "urgency": "high", "evidence": "hot lead!!"}
    low = {"note_id": 2, "urgency": "low", "evidence": "no rush"}
    assert total(f, urgencies=[high]) == base + 30
    assert total(f, urgencies=[{"note_id": 1, "urgency": "medium", "evidence": "keen"}]) == base + 15
    assert total(f, urgencies=[low]) == base - 10
    assert total(f, urgencies=[low, high]) == base + 30
    assert total(f, urgencies=[{"note_id": 1, "urgency": "high", "evidence": None}]) == base
    assert "hot lead!!" in score(f, urgencies=[high])["reason"]


def test_time_pressure_uses_the_strongest_deadline_not_the_sum():
    f = facts([action("send demo", deadline="Friday"), action("send docs", deadline="15 Dec"),
               action("call him", kind="internal_todo", deadline="Monday")])
    result = score(f)
    time_factors = [x for x in result["factors"] if x["reason"].startswith(("Promise", "Your to-do"))]
    assert len(time_factors) == 1 and time_factors[0]["points"] == 25


@pytest.mark.parametrize("kind, deadline, expected", [
    ("promised_to_customer", "tomorrow", 25), ("promised_to_customer", "15 Dec", 20),
    ("promised_to_customer", "next quarter", 8), ("promised_to_customer", None, 10),
    ("internal_todo", "Monday", 12), ("internal_todo", "5 Dec", 10),
    ("internal_todo", "next quarter", 4), ("internal_todo", None, 3),
])
def test_deadline_points(kind, deadline, expected):
    factor = score(facts([action("do the thing", kind=kind, deadline=deadline)]))["factors"][0]
    assert factor["points"] == expected


def test_promises_and_requests_are_counted_and_capped():
    f = facts([action(f"send item number {i}") for i in "abcd"], [request(f"asked about {w}") for w in "abcde"])
    by_reason = {x["reason"]: x["points"] for x in score(f)["factors"]}
    assert by_reason["4 promise(s) made to the customer"] == 12
    assert by_reason["5 customer request(s)"] == 9


def test_a_deadline_stated_by_the_customer_counts_but_other_numbers_do_not():
    assert any("stated their own deadline" in x["reason"]
               for x in score(facts(requests=[request("pilot proposal before 20 Dec")]))["factors"])
    assert not any("stated their own deadline" in x["reason"]
                   for x in score(facts(requests=[request("wants 50 licences")]))["factors"])
    assert not any("stated their own deadline" in x["reason"]
                   for x in score(facts(requests=[request("wants onsite visit next quarter")]))["factors"])


def test_opportunity_stage_counts_the_best_open_one_and_ignores_value():
    opps = [{"name": "A", "stage": "Qualification"}, {"name": "B", "stage": "Negotiation"},
            {"name": "C", "stage": "Closed Lost"}]
    assert best_open_stage(opps)["name"] == "B"
    f = facts([action("send demo")])
    assert total(f, opportunities=opps) == total(f) + 15
    assert total(f, opportunities=[{"name": "X", "stage": "Closed Lost"}]) == total(f)
    with_value = [{"name": "A", "stage": "Proposal", "value_amount": 9_999_999}]
    without_value = [{"name": "A", "stage": "Proposal"}]
    assert total(f, opportunities=with_value) == total(f, opportunities=without_value)
    assert any("account-level" in x["reason"] for x in score(f, opportunities=opps)["factors"])


def test_negative_budget_signals_lower_the_score():
    f = facts([action("send demo")])
    base = total(f)
    assert total(facts([action("send demo")], budgets=["budget NOT approved yet"])) == base - 10
    assert total(facts([action("send demo")], budgets=["no budget this year"])) == base - 10
    assert total(facts([action("send demo")], budgets=["budget approved"])) == base
    assert total(facts([action("send demo")], budgets=["budget approved", "budget NOT approved yet"])) == base - 10


def test_one_promise_with_conflicting_deadlines_is_counted_once():
    f = facts([action("Send demo link", deadline="Monday", notes=(6,)),
               action("Send the demo link to Ishaan", deadline="Thursday", notes=(13,))])
    result = score(f)
    assert any("1 promise(s)" in x["reason"] for x in result["factors"])
    time_factor = result["factors"][0]
    assert time_factor["points"] == 25 and "Monday / Thursday" in time_factor["reason"]


def test_reason_names_the_tier_the_score_and_the_three_biggest_factors():
    f = facts([action("send demo slots", deadline="Friday")], [request("fleet demo")])
    result = score(f, urgencies=[{"note_id": 1, "urgency": "high", "evidence": "hot lead!!"}],
                   opportunities=[{"name": "Rollout", "stage": "Proposal"}])
    assert result["tier"] == "high" and result["reason"].startswith(f"High ({result['score']}):")
    assert result["reason"].count("; ") == 2
    assert result["score"] == sum(x["points"] for x in result["factors"])


def test_scoring_is_deterministic_and_does_not_change_its_input():
    f = facts([action("send demo", deadline="Friday")], [request("a demo")], ["budget NOT approved"])
    before = copy.deepcopy(f)
    assert score(f) == score(f)
    assert f == before


# ---------- regression on the 24 real conversations ----------

CRM = json.loads((BASE_DIR / "data" / "crm_seed.json").read_text(encoding="utf-8"))
LABELS = json.loads((BASE_DIR / "eval" / "expected_labels.json").read_text(encoding="utf-8"))["conversations"]
CONVERSATIONS = build_conversations(sample_notes(CRM["accounts"], CRM["contacts"]))
NOTES = {n["note_id"]: n["extraction"] for n in sample_notes(CRM["accounts"], CRM["contacts"])}
OPPORTUNITIES = {}
for _o in CRM["opportunities"]:
    OPPORTUNITIES.setdefault(_o["account_id"], []).append(_o)
LABELLED_TIER = {frozenset(int(n[1:]) for n in c["notes"]): c["priority_tier"] for c in LABELS.values()}
RANK = {"none": 0, "low": 1, "medium": 2, "high": 3}


def scored():
    rows = []
    for number, conv in enumerate(CONVERSATIONS, start=1):  # numbered like the conversation ids in the database
        urgencies = [{"note_id": n, "urgency": NOTES[n]["urgency"], "evidence": NOTES[n]["urgency_evidence"]}
                     for n in conv["note_ids"] if NOTES[n]["urgency"]]
        result = score_conversation(conv["facts"], conv["followup_required"], urgencies,
                                    OPPORTUNITIES.get(conv["account_id"], []))
        rows.append((number, result, LABELLED_TIER[frozenset(conv["note_ids"])]))
    return rows


def test_real_conversation_scores():
    scores = {number: result["score"] for number, result, _ in scored()}
    assert scores == {1: 74, 2: 34, 3: 52, 4: 29, 5: 61, 6: 47, 7: 0, 8: 15, 9: 30, 10: 3, 11: 17, 12: 49,
                      13: 49, 14: 12, 15: 0, 16: 19, 17: 21, 18: 21, 19: 9, 20: 24, 21: 6, 22: 28, 23: 0, 24: 9}


def test_real_conversations_ordering_against_the_labeled_tiers():
    """Measured, not tuned: pairs of conversations whose labeled tiers differ should be ordered by score."""
    rows = scored()
    pairs = correct = ties = 0
    for a, b in itertools.combinations(rows, 2):
        if RANK[a[2]] == RANK[b[2]]:
            continue
        pairs += 1
        if a[1]["score"] == b[1]["score"]:
            ties += 1
        elif (a[1]["score"] > b[1]["score"]) == (RANK[a[2]] > RANK[b[2]]):
            correct += 1
    assert (correct, pairs, ties) == (170, 183, 3)


def test_real_conversations_tier_agreement_and_the_known_disagreements():
    rows = scored()
    disagreements = [number for number, result, label in rows if result["tier"] != label]
    assert len(rows) - len(disagreements) == 16
    # labeled 'medium' but scored 'low' (fresh leads without urgency or a deadline), and one labeled 'high'
    assert disagreements == [8, 13, 14, 16, 18, 19, 20, 21]


def test_no_follow_up_conversations_have_tier_none():
    none_numbers = [number for number, result, _ in scored() if result["tier"] == "none"]
    assert none_numbers == [7, 15, 23]