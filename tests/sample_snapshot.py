"""What the matcher and Gemini produced for the 34 sample notes (snapshot of real output,
model gemini-3.5-flash-lite, prompt extract-v1). Used by regression tests that must not
call the API. For notes without details only the follow-up status matters.
"""
import json

from backend.config import BASE_DIR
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


PROMISED, INTERNAL = "promised_to_customer", "internal_todo"

DETAILS = {
    1: dict(actions=[_action("send demo slots", PROMISED, "Friday")],
            requests=[_request("fleet telematics demo for Pune depot")]),
    2: dict(actions=[_action("email integration docs", PROMISED)],
            requests=[_request("fraud analytics API integration")]),
    3: dict(requests=[_request("safety analytics for field techs")]),
    4: dict(actions=[_action("share proposal draft", PROMISED)], requests=[_request("wants pricing breakdown")]),
    5: dict(actions=[_action("Send case study pdf and intro to agronomy team", PROMISED, "15 Dec")]),
    6: dict(actions=[_action("Send demo link", PROMISED, "Monday")],
            requests=[_request("learning analytics dashboard demo")]),
    8: dict(actions=[_action("ping him Monday", INTERNAL, "Monday")],
            requests=[_request("wants quote for asset tracker")]),
    9: dict(actions=[_action("check with product and revert", PROMISED)],
            requests=[_request("incident reporting feature included")]),
    10: dict(actions=[_action("Send overview", INTERNAL, "end of week")],
             requests=[_request("Asked about technician safety analytics")]),
    11: dict(requests=[_request("lab scheduling")], budgets=["budget approved"]),
    12: dict(actions=[_action("will arrange onsite visit", INTERNAL, "next quarter")],
             requests=[_request("wants onsite visit next quarter")]),
    13: dict(actions=[_action("Send the demo link to Ishaan", PROMISED, "Thursday")],
             requests=[_request("asked about student data privacy")]),
    14: dict(actions=[_action("Email sandbox access details", PROMISED, "tomorrow")],
             requests=[_request("Wants API sandbox")]),
    15: dict(actions=[_action("Send walkthrough video", PROMISED, "this week")],
             requests=[_request("Mobile app demo for his techs")]),
    16: dict(actions=[_action("send proposal", INTERNAL, "before 20 Dec")],
             requests=[_request("pilot proposal before 20 Dec")], budgets=["for budget cycle"]),
    17: dict(budgets=["budget NOT approved yet"]),
    19: dict(actions=[_action("call him next week about the dashboard", INTERNAL, "next week")]),
    20: dict(budgets=["no budget this year"]),
    21: dict(actions=[_action("Will send quote", PROMISED)],
             budgets=["budget around 35k USD for inspection automation"]),
    22: dict(actions=[_action("send brochure", INTERNAL)], requests=[_request("Send brochure")]),
    23: dict(requests=[_request("wants to see crop advisory demo")]),
    24: dict(actions=[_action("send overview", INTERNAL)], requests=[_request("Asked about procurement portal")]),
    25: dict(requests=[_request("Wants a pilot at Ahmedabad site")]),
    26: dict(actions=[_action("Send partner deck", INTERNAL)], requests=[_request("Partner deck")]),
    27: dict(actions=[_action("Provide sample report format", INTERNAL)],
             requests=[_request("asked for sample report format")]),
    28: dict(actions=[_action("Quote to follow", INTERNAL)],
             budgets=["budget is 50k USD actually, per his email."]),
    30: dict(actions=[_action("Will send partnership terms", PROMISED)],
             requests=[_request("Wants partnership terms")]),
    31: dict(actions=[_action("Send sample data schema", INTERNAL, "5 Dec")],
             requests=[_request("sample data schema")]),
    32: dict(actions=[_action("Send pilot scope doc", PROMISED)]),
    33: dict(actions=[_action("Send sample report by Friday", INTERNAL, "Friday"),
                      _action("Ask Tanvi for her email", INTERNAL)],
             requests=[_request("Needs sample report")]),
    34: dict(actions=[_action("keep in touch", INTERNAL)]),
}
NO_FOLLOW_UP = {7, 20, 29}
UNCLEAR_FOLLOW_UP = {18}
URGENCY = {  # (urgency, evidence) exactly as extracted; every other note had none
    1: ("high", "Very keen, wants to close this qtr."),
    5: ("high", "hot lead!!"),
    7: ("low", "predictive maintenance not a priority this yr"),
    34: ("low", "no rush"),
}
EVENTS = {1: ("TechExpo India 2026", "2026-09-10"), 2: ("Industry Connect Summit 2026", "2026-10-22")}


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
            "urgency": URGENCY.get(note_no, (None, None))[0],
            "urgency_evidence": URGENCY.get(note_no, (None, None))[1],
        }
        notes.append({
            "note_id": note_no,
            "event_id": 1 if note_no <= 18 else 2,
            "extraction": extraction,
            "match": match_person(person, company, accounts, contacts),
        })
    return notes


def populate_database(conn) -> None:
    """Insert the seed CRM, two events, the 34 notes and their extractions into an initialised database."""
    crm = json.loads((BASE_DIR / "data" / "crm_seed.json").read_text(encoding="utf-8"))
    for a in crm["accounts"]:
        conn.execute(
            "INSERT INTO accounts (id, name, aliases, industry, region) VALUES (?, ?, ?, ?, ?)",
            (a["id"], a["name"], json.dumps(a["aliases"]), a.get("industry"), a.get("region")),
        )
    for k in crm["contacts"]:
        conn.execute(
            "INSERT INTO contacts (id, account_id, full_name, aliases, email, phone, job_title) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (k["id"], k["account_id"], k["full_name"], json.dumps(k["aliases"]),
             k.get("email"), k.get("phone"), k.get("job_title")),
        )
    for o in crm.get("opportunities", []):
        conn.execute(
            "INSERT INTO opportunities (id, account_id, name, stage, product_interest, value_amount, "
            "currency, expected_close_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (o["id"], o["account_id"], o["name"], o["stage"], o["product_interest"],
             o["value_amount"], o["currency"], o["expected_close_date"]),
        )
    for event_id, (name, date) in EVENTS.items():
        conn.execute("INSERT INTO event_sessions (id, name, event_date) VALUES (?, ?, ?)", (event_id, name, date))
    for note in sample_notes(crm["accounts"], crm["contacts"]):
        conn.execute(
            "INSERT INTO event_notes (id, event_id, source_type, raw_text, normalized_text) "
            "VALUES (?, ?, 'typed', ?, ?)",
            (note["note_id"], note["event_id"], f"note {note['note_id']}", f"note {note['note_id']}"),
        )
        conn.execute(
            "INSERT INTO extracted_records (note_id, model_name, prompt_version, extraction_json, status) "
            "VALUES (?, 'snapshot', 'test', ?, 'valid')",
            (note["note_id"], json.dumps(note["extraction"])),
        )
    conn.commit()