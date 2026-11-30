"""What the matcher and Gemini produced for the 34 sample notes (snapshot of real output,
model gemini-3.5-flash-lite, prompt extract-v1). Used by regression tests that must not
call the API. Only the multi-note conversations need their action items and budget
statements; for the other notes only the follow-up status matters.
"""
from backend.services.crm_matcher import match_person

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


def _action(description, kind, deadline=None):
    return {"description": description, "kind": kind, "deadline_phrase": deadline, "evidence": description}


def _request(text):
    return {"text": text, "evidence": text}


DETAILS = {
    3: dict(requests=[_request("safety analytics for field techs")]),
    9: dict(actions=[_action("check with product and revert", "promised_to_customer")],
            requests=[_request("incident reporting feature included")]),
    16: dict(actions=[_action("send proposal", "internal_todo", "before 20 Dec")],
             requests=[_request("pilot proposal before 20 Dec")], budgets=["for budget cycle"]),
    6: dict(actions=[_action("Send demo link", "promised_to_customer", "Monday")],
            requests=[_request("learning analytics dashboard demo")]),
    13: dict(actions=[_action("Send the demo link to Ishaan", "promised_to_customer", "Thursday")],
             requests=[_request("asked about student data privacy")]),
    11: dict(requests=[_request("lab scheduling")], budgets=["budget approved"]),
    17: dict(budgets=["budget NOT approved yet"]),
    21: dict(actions=[_action("Will send quote", "promised_to_customer")],
             budgets=["budget around 35k USD for inspection automation"]),
    28: dict(actions=[_action("Quote to follow", "internal_todo")],
             budgets=["budget is 50k USD actually, per his email."]),
    23: dict(requests=[_request("wants to see crop advisory demo")]),
    31: dict(actions=[_action("Send sample data schema", "internal_todo", "5 Dec")],
             requests=[_request("sample data schema")]),
    25: dict(requests=[_request("Wants a pilot at Ahmedabad site")]),
    32: dict(actions=[_action("Send pilot scope doc", "promised_to_customer")]),
    27: dict(actions=[_action("Provide sample report format", "internal_todo")],
             requests=[_request("asked for sample report format")]),
    33: dict(actions=[_action("Send sample report by Friday", "internal_todo", "Friday"),
                      _action("Ask Tanvi for her email", "internal_todo")],
             requests=[_request("Needs sample report")]),
    30: dict(actions=[_action("Will send partnership terms", "promised_to_customer")],
             requests=[_request("Wants partnership terms")]),
    34: dict(actions=[_action("keep in touch", "internal_todo")]),
}
NO_FOLLOW_UP = {7, 20, 29}
UNCLEAR_FOLLOW_UP = {18}


def sample_notes(accounts, contacts) -> list[dict]:
    notes = []
    for note_no, person, company in PAIRS:
        detail = DETAILS.get(note_no, {})
        unclear = note_no in UNCLEAR_FOLLOW_UP
        extraction = {
            "person_name": person,
            "company_name": company,
            "conversation_topic": None,
            "follow_up": "no" if note_no in NO_FOLLOW_UP else ("unclear" if unclear else "yes"),
            "needs_human_review": unclear,
            "review_reasons": ["verification: follow-up status is unclear"] if unclear else [],
            "action_items": detail.get("actions", []),
            "customer_requests": detail.get("requests", []),
            "budget_statements": detail.get("budgets", []),
        }
        notes.append({
            "note_id": note_no,
            "event_id": 1 if note_no <= 18 else 2,
            "extraction": extraction,
            "match": match_person(person, company, accounts, contacts),
        })
    return notes