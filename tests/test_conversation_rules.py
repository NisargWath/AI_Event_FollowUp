import pytest

from backend.services.conversation_rules import amounts, detect_conflicts, polarity, same_phrase


def action(description, deadline=None, kind="promised_to_customer"):
    return {"description": description, "kind": kind, "deadline_phrase": deadline}


def note(note_id, actions=(), budgets=(), follow_up="yes"):
    return {"note_id": note_id, "actions": list(actions), "budgets": list(budgets), "follow_up": follow_up}


def types(*notes):
    return [c["type"] for c in detect_conflicts(list(notes))]


# ---------- helpers ----------

def test_amounts_need_a_currency_or_magnitude():
    assert amounts("needs it before 20 Dec") == []
    assert amounts("for budget cycle") == []
    assert amounts("meeting at 5 pm") == []
    assert amounts("budget around 35k USD") == [(35000.0, "USD")]


def test_amounts_understand_common_formats():
    assert amounts("35k") == [(35000.0, None)]
    assert amounts("Rs 5,000") == [(5000.0, "INR")]
    assert amounts("$500") == [(500.0, "USD")]
    assert amounts("2 lakh INR") == [(200000.0, "INR")]
    assert amounts("1.5 million dollars") == [(1500000.0, "USD")]
    assert amounts("2 crore") == [(20000000.0, None)]


def test_polarity_ignores_negations_and_hedges_in_the_core():
    assert polarity("budget approved") == (False, ["budget", "approved"])
    assert polarity("budget NOT approved yet") == (True, ["budget", "approved"])


def test_same_phrase_matches_rewordings_of_one_action():
    assert same_phrase("Send demo link", "Send the demo link to Ishaan")
    assert same_phrase("send proposal", "Send proposal")


def test_same_phrase_rejects_different_actions():
    assert not same_phrase("Will send quote", "Quote to follow")
    assert not same_phrase("send proposal", "check with product and revert")
    assert not same_phrase("Provide sample report format", "Send sample report by Friday")
    assert not same_phrase("send", "send the proposal")  # one word is too little to call it the same action


# ---------- conflicts ----------

def test_deadline_mismatch_on_the_same_action():
    found = detect_conflicts([
        note(6, [action("Send demo link", "Monday")]),
        note(13, [action("Send the demo link to Ishaan", "Thursday")]),
    ])
    assert [c["type"] for c in found] == ["deadline_mismatch"]
    assert found[0]["notes"] == [6, 13]
    assert "Monday" in found[0]["message"] and "Thursday" in found[0]["message"]


def test_same_deadline_is_not_a_conflict():
    assert types(
        note(1, [action("Send demo link", "Friday")]),
        note(2, [action("Send the demo link", "friday")]),
    ) == []


def test_different_actions_with_different_deadlines_are_not_a_conflict():
    assert types(
        note(1, [action("send proposal", "before 20 Dec")]),
        note(2, [action("check with product and revert", "Monday")]),
    ) == []


def test_only_one_deadline_is_not_a_conflict():
    assert types(
        note(1, [action("Provide sample report format")]),
        note(2, [action("Provide the sample report format", "Friday")]),
    ) == []


def test_budget_amount_mismatch():
    assert types(
        note(21, budgets=["budget around 35k USD for inspection automation"]),
        note(28, budgets=["budget is 50k USD actually, per his email."]),
    ) == ["budget_amount_mismatch"]


def test_same_budget_amount_is_not_a_conflict():
    assert types(
        note(1, budgets=["budget around 35k USD"]),
        note(2, budgets=["budget is 35k USD"]),
    ) == []


def test_budget_polarity_mismatch():
    assert types(
        note(11, budgets=["budget approved"]),
        note(17, budgets=["budget NOT approved yet"]),
    ) == ["budget_polarity_mismatch"]


def test_unrelated_budget_statements_are_not_a_conflict():
    assert types(
        note(1, budgets=["for budget cycle"]),
        note(2, budgets=["no budget this year"]),
    ) == []


def test_follow_up_yes_versus_no_is_a_conflict():
    assert types(note(1, follow_up="yes"), note(2, follow_up="no")) == ["follow_up_mismatch"]
    assert types(note(1, follow_up="yes"), note(2, follow_up="unclear")) == []


def test_a_single_note_has_no_cross_note_conflicts():
    assert types(note(1, [action("send demo", "Monday"), action("send demo", "Friday")])) == []


def test_real_extractor_output_conflicts_only_where_labeled():
    """Action items and budget statements Gemini actually produced for the 8 multi-note conversations."""
    conversations = {
        "C17": [note(3), note(9, [action("check with product and revert")]),
                note(16, [action("send proposal", "before 20 Dec", "internal_todo")], ["for budget cycle"])],
        "C18": [note(6, [action("Send demo link", "Monday")]),
                note(13, [action("Send the demo link to Ishaan", "Thursday")]),
                note(18, follow_up="unclear")],
        "C19": [note(11, budgets=["budget approved"]), note(17, budgets=["budget NOT approved yet"])],
        "C20": [note(21, [action("Will send quote")], ["budget around 35k USD for inspection automation"]),
                note(28, [action("Quote to follow", kind="internal_todo")], ["budget is 50k USD actually, per his email."])],
        "C21": [note(23), note(31, [action("Send sample data schema", "5 Dec", "internal_todo")])],
        "C22": [note(25), note(32, [action("Send pilot scope doc")])],
        "C23": [note(27, [action("Provide sample report format", kind="internal_todo")]),
                note(33, [action("Send sample report by Friday", "Friday", "internal_todo"),
                          action("Ask Tanvi for her email", kind="internal_todo")])],
        "C24": [note(30, [action("Will send partnership terms")]), note(34, [action("keep in touch", kind="internal_todo")])],
    }
    expected = {"C18": ["deadline_mismatch"], "C19": ["budget_polarity_mismatch"], "C20": ["budget_amount_mismatch"]}
    for key, notes in conversations.items():
        assert types(*notes) == expected.get(key, []), key