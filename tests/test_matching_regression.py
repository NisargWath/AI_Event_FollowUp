"""All 34 sample notes: the person and company strings are what Gemini actually
extracted (snapshot of real model output, model gemini-3.5-flash-lite, prompt extract-v1),
matched against the seed CRM and compared with eval/expected_labels.json.
Matching is deterministic, so this measures the matcher on its own, apart from extraction noise.
"""
import json

import pytest

from backend.config import BASE_DIR
from backend.services.crm_matcher import match_person

CRM = json.loads((BASE_DIR / "data" / "crm_seed.json").read_text(encoding="utf-8"))
LABELS = json.loads((BASE_DIR / "eval" / "expected_labels.json").read_text(encoding="utf-8"))["notes"]

PAIRS = [
    (1, "Rahul Mehta", "Northwind Logistics"),
    (2, "Aditi Nair", "Cobalt Fintech"),
    (3, "Anjali Verma", "Helio Grid"),
    (4, "Dr Meera Joshi", "Orchid Health Diagnostics"),
    (5, "Harish Patil", "GreenFurrow"),
    (6, "Ishaan Banerjee", "Lumen Learning Labs"),
    (7, "Suresh Iyer", "Bluepeak"),
    (8, "Sandy", None),
    (9, "Anjali", None),
    (10, "Priya Shah", "Helio Grid"),
    (11, "Faisal Khan", "Orchid Health"),
    (12, "Preya Shaw", "Northwnd"),
    (13, "Ishaan", None),
    (14, "Karan Malhotr", "Cobalt Fintch"),
    (15, "Rob", "HelioGrid"),
    (16, "Anjali V", None),
    (17, "Faisal Khan", "Orchid"),
    (18, "Ishaan", None),
    (19, "Rahul Mehta", None),
    (20, "Kavi", "Saffron Retail"),
    (21, "Rohan Sethi", "Tessera Telecom"),
    (22, "Vikram Rao", "Cobalt Fintech"),
    (23, "Pooja Jadhav", "GreenFurrow"),
    (24, "Ankit Sharma", "Tessera Telecom"),
    (25, "Manny", "Ironvale"),
    (26, "Dinesh Pawar", "Zenith Cloud"),
    (27, "Tanvi Desai", "Orchid"),
    (28, "Rohan Sethi", "Tessera"),
    (29, "Arjun Bhatia", "Saffron Retail"),
    (30, "Amit Choudhary", None),
    (31, "Pooja J", "GreenFurrow"),
    (32, "Manish Agarwal", "Ironvale"),
    (33, "Tanvi", None),
    (34, "Amit C", None),
]


def run(person, company):
    return match_person(person, company, CRM["accounts"], CRM["contacts"])


def test_all_34_sample_notes_are_covered():
    assert [n for n, _, _ in PAIRS] == list(range(1, 35))
    assert set(LABELS) == {f"N{n:02d}" for n in range(1, 35)}


@pytest.mark.parametrize("note_no, person, company", PAIRS)
def test_matcher_agrees_with_expected_label(note_no, person, company):
    label = LABELS[f"N{note_no:02d}"]
    result = run(person, company)
    assert result["status"] == label["match_status"]

    if label["match_status"] == "auto_matched":
        assert result["contact_id"] == label["contact_id"]
        assert result["account_id"] == label["account_id"]
    elif label["match_status"] == "needs_review":
        # a human decides, so the right contact only has to be offered
        if label["contact_id"] is not None:
            assert label["contact_id"] in [c["contact_id"] for c in result["candidates"]]
    else:
        assert result["contact_id"] is None
        assert result["account_id"] == label["account_id"]


def test_no_wrong_auto_matches():
    wrong = []
    for note_no, person, company in PAIRS:
        result = run(person, company)
        if result["status"] == "auto_matched":
            if result["contact_id"] != LABELS[f"N{note_no:02d}"]["contact_id"]:
                wrong.append(note_no)
    assert wrong == []