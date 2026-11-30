import json

import pytest

from backend.config import BASE_DIR
from backend.services.crm_matcher import (
    MAX_CANDIDATES,
    company_tokens,
    match_company,
    match_person,
    person_tokens,
)

CRM = json.loads((BASE_DIR / "data" / "crm_seed.json").read_text(encoding="utf-8"))
ACCOUNTS, CONTACTS = CRM["accounts"], CRM["contacts"]


def match(person, company=None, contacts=None):
    return match_person(person, company, ACCOUNTS, contacts or CONTACTS)


def ids(result):
    return [c["contact_id"] for c in result["candidates"]]


# ---------- normalization ----------

def test_person_tokens_ignore_case_honorifics_and_punctuation():
    assert person_tokens("Dr. Meera  Joshi") == ["meera", "joshi"]
    assert person_tokens("DR meera JOSHI") == ["meera", "joshi"]


def test_person_tokens_apostrophes_and_accents():
    assert person_tokens("Robert D\u2019Souza") == person_tokens("Robert D'Souza") == ["robert", "dsouza"]
    assert person_tokens("Zo\u00eb") == ["zoe"]


def test_company_tokens_drop_legal_suffixes():
    assert company_tokens("Northwind Logistics Pvt. Ltd.") == ["northwind", "logistics"]


def test_empty_inputs_give_no_tokens():
    assert person_tokens(None) == [] and company_tokens("") == []


# ---------- company matching ----------

@pytest.mark.parametrize(
    "text, account_id, factor",
    [
        ("Northwind Logistics Pvt Ltd", 1, 1.0),
        ("northwind", 1, 1.0),
        ("HelioGrid", 2, 1.0),
        ("Orchid Health", 5, 1.0),
        ("Cobalt Fintech", 4, 0.95),
        ("Cobalt Fintch", 4, 0.95),
        ("Northwnd", 1, 0.95),
    ],
)
def test_company_matches(text, account_id, factor):
    found = match_company(text, ACCOUNTS)
    assert found["account_id"] == account_id
    assert found["factor"] == factor


@pytest.mark.parametrize("text", ["Labs", "Systems", "Health", "Fintech", "Cloud", "Zenith Cloud"])
def test_generic_or_unknown_company_does_not_match(text):
    assert match_company(text, ACCOUNTS) is None


def test_missing_company_does_not_match():
    assert match_company(None, ACCOUNTS) is None


def test_ambiguous_company_does_not_match():
    accounts = [
        {"id": 1, "name": "Acme One", "aliases": ["Acme"]},
        {"id": 2, "name": "Acme Two", "aliases": ["Acme"]},
    ]
    assert match_company("Acme", accounts) is None


# ---------- person matching ----------

def test_exact_name_and_company_auto_matches():
    r = match("Rahul Mehta", "Northwind Logistics")
    assert (r["status"], r["contact_id"], r["account_id"], r["confidence"]) == ("auto_matched", 1, 1, 1.0)
    assert ids(r) == [1, 2]  # the other Rahul is listed but far behind


def test_same_name_without_company_needs_review():
    r = match("Rahul Mehta")
    assert r["status"] == "needs_review" and r["contact_id"] is None
    assert sorted(ids(r)) == [1, 2]
    assert "too close" in r["decision_reason"]


def test_unique_alias_with_company_auto_matches():
    r = match("Rob", "HelioGrid")
    assert (r["status"], r["contact_id"]) == ("auto_matched", 6)


def test_shared_nickname_needs_review():
    r = match("Sandy")
    assert r["status"] == "needs_review"
    assert sorted(ids(r)) == [5, 27]


def test_first_name_only_needs_review():
    r = match("Anjali")
    assert r["status"] == "needs_review" and r["contact_id"] is None
    assert ids(r) == [7]
    assert r["confidence"] == pytest.approx(0.675)
    assert "below" in r["decision_reason"]


def test_first_name_and_initial_without_company_auto_matches():
    r = match("Amit C")
    assert (r["status"], r["contact_id"], r["account_id"]) == ("auto_matched", 26, None)
    assert r["confidence"] == pytest.approx(0.765)


def test_first_name_and_initial_with_company():
    r = match("Pooja J", "GreenFurrow")
    assert (r["status"], r["contact_id"]) == ("auto_matched", 19)
    assert r["confidence"] == pytest.approx(0.85)


def test_misspelled_name_and_company_needs_review_with_right_candidate():
    r = match("Preya Shaw", "Northwnd")
    assert r["status"] == "needs_review" and r["contact_id"] is None
    assert 3 in ids(r)
    assert r["account_id"] == 1  # the account the note itself names
    assert r["confidence"] == pytest.approx(0.646, abs=0.001)


def test_light_typo_with_matching_company_auto_matches():
    r = match("Karan Malhotr", "Cobalt Fintch")
    assert (r["status"], r["contact_id"]) == ("auto_matched", 12)
    assert r["confidence"] == pytest.approx(0.778, abs=0.001)


def test_conflict_guard_exact_name_at_other_company():
    r = match("Priya Shah", "Helio Grid")
    assert r["status"] == "needs_review" and r["contact_id"] is None
    assert ids(r) == [4, 3]  # the fuzzy match at the right company leads, the exact name follows
    assert "matches Priya Shah exactly" in r["decision_reason"]


def test_exact_name_at_conflicting_company_needs_review():
    r = match("Vikram Rao", "Cobalt Fintech")
    assert r["status"] == "needs_review"
    assert ids(r) == [8]
    assert r["confidence"] == pytest.approx(0.35)


def test_exact_name_with_unknown_company_needs_review():
    r = match("Suresh Iyer", "Zenith Cloud")
    assert r["status"] == "needs_review"
    assert r["confidence"] == pytest.approx(0.60)


def test_unknown_person_at_known_account_is_no_match_but_keeps_account():
    r = match("Ankit Sharma", "Tessera Telecom")
    assert (r["status"], r["contact_id"], r["account_id"], r["candidates"]) == ("no_match", None, 9, [])


def test_unknown_person_and_company_is_no_match():
    r = match("Dinesh Pawar", "Zenith Cloud")
    assert (r["status"], r["account_id"], r["confidence"]) == ("no_match", None, 0.0)


def test_missing_person_name_is_no_match():
    r = match(None, "Northwind")
    assert r["status"] == "no_match"
    assert "no person name" in r["decision_reason"]
    assert r["account_id"] == 1


def test_contact_without_account_matches_with_null_account():
    r = match("Amit Choudhary")
    assert (r["status"], r["contact_id"], r["account_id"]) == ("auto_matched", 26, None)


def test_honorific_differences_are_normalized():
    assert match("Dr. Meera Joshi", "Orchid")["match_method"] == "exact"
    assert match("Dr Meera Joshi", "Orchid")["match_method"] == "normalized"
    assert match("Meera Joshi", "Orchid")["contact_id"] == 13


def test_candidates_are_capped_and_ordered():
    contacts = [
        {"id": i, "account_id": None, "full_name": "Jo Smith", "aliases": []} for i in range(1, 6)
    ]
    r = match("Jo Smith", None, contacts=contacts)
    assert len(r["candidates"]) == MAX_CANDIDATES
    assert ids(r) == [1, 2, 3]


def test_every_candidate_explains_itself():
    r = match("Rahul Mehta", "Northwind Logistics")
    for candidate in r["candidates"]:
        assert len(candidate["reasons"]) == 2 and all(candidate["reasons"])


def test_result_does_not_depend_on_contact_order():
    forward = match("Priya Shah", "Helio Grid")
    backward = match("Priya Shah", "Helio Grid", contacts=list(reversed(CONTACTS)))
    assert forward == backward


def test_every_seeded_contact_matches_itself_by_full_name_and_company():
    by_id = {a["id"]: a for a in ACCOUNTS}
    for contact in CONTACTS:
        if contact["account_id"] is None:
            continue
        r = match(contact["full_name"], by_id[contact["account_id"]]["name"])
        assert r["status"] == "auto_matched", contact["full_name"]
        assert r["contact_id"] == contact["id"], contact["full_name"]


def test_confidence_stays_between_zero_and_one():
    companies = [None] + [a["name"] for a in ACCOUNTS]
    for contact in CONTACTS:
        for company in companies:
            r = match(contact["full_name"], company)
            assert 0.0 <= r["confidence"] <= 1.0
            assert all(0.0 <= c["confidence"] <= 1.0 for c in r["candidates"])

def test_tie_reason_names_the_accounts():
    r = match("Rahul Mehta")
    assert "Rahul Mehta at Northwind Logistics Pvt Ltd" in r["decision_reason"]
    assert "Rahul Mehta at Cobalt Fintech Solutions" in r["decision_reason"]
