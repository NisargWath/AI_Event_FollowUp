"""Group notes into conversations and merge their facts. Pure functions, no I/O.

A conversation is one person at one event. Input notes look like
{"note_id", "event_id", "extraction": {...}, "match": {...}} (the stored
extraction and CRM match of each note).
"""
from .conversation_rules import detect_conflicts, same_phrase, words
from .crm_matcher import CONFLICTING_COMPANY, EXACT_NAME, company_tokens, person_tokens

CONFIDENT_STATUSES = {"auto_matched", "confirmed"}
FOLLOW_UP_UNCLEAR_REASON = "verification: follow-up status is unclear"
_KIND_RANK = {"promised_to_customer": 0, "customer_to_do": 1, "internal_todo": 2}


def _is_confident(note) -> bool:
    match = note["match"]
    return match["status"] in CONFIDENT_STATUSES and match["contact_id"] is not None

def _new_contact_resolution(note):
    resolution = note["match"].get("resolution") or {}
    if resolution.get("type") == "new_contact":
        return resolution
    return None


def _exact_name_conflict(match) -> bool:
    return any(
        c["name_score"] == EXACT_NAME and c["company_factor"] == CONFLICTING_COMPANY
        for c in match["candidates"]
    )



def group_notes(notes: list[dict]) -> list[dict]:
    """Group confirmed CRM contacts and explicitly resolved new contacts."""
    groups: dict = {}
    confident_contacts: dict = {}

    # 1. Existing CRM contacts.
    for note in notes:
        if _is_confident(note):
            contact_id = note["match"]["contact_id"]
            groups.setdefault(
                ("contact", note["event_id"], contact_id), []
            ).append(note)
            confident_contacts.setdefault(note["event_id"], set()).add(contact_id)

    # 2. Unresolved notes and explicitly confirmed new contacts.
    for note in notes:
        if _is_confident(note):
            continue

        resolution = _new_contact_resolution(note)

        if resolution:
            key = (
                "new_contact",
                note["event_id"],
                tuple(person_tokens(resolution["name"])),
                tuple(company_tokens(resolution["company"])),
            )
        else:
            match, key = note["match"], None

            if match["status"] == "needs_review" and not _exact_name_conflict(match):
                usable = {
                    c["contact_id"]
                    for c in match["candidates"]
                    if c["company_factor"] != CONFLICTING_COMPANY
                }
                hits = usable & confident_contacts.get(note["event_id"], set())

                if len(hits) == 1:
                    key = (
                        "contact",
                        note["event_id"],
                        next(iter(hits)),
                    )

            if key is None:
                extraction = note["extraction"]
                key = (
                    "unresolved",
                    note["event_id"],
                    match["status"],
                    tuple(person_tokens(extraction.get("person_name"))),
                    tuple(company_tokens(extraction.get("company_name"))),
                    tuple(sorted(c["contact_id"] for c in match["candidates"])),
                )

        groups.setdefault(key, []).append(note)

    result = []

    for key, members in groups.items():
        members = sorted(members, key=lambda n: n["note_id"])

        person_resolution = (
            _new_contact_resolution(members[0])
            if key[0] == "new_contact"
            else None
        )

        result.append({
            "contact_id": key[2] if key[0] == "contact" else None,
            "person_resolution": person_resolution,
            "notes": members,
        })

    return sorted(result, key=lambda g: g["notes"][0]["note_id"])



# ---------- merging facts ----------

def _follow_up_status(values: list[str]) -> str:
    if "yes" in values and "no" in values:
        return "conflict"
    if "yes" in values:
        return "yes"
    if "no" in values:
        return "no"
    return "unclear"


def _merge_actions(notes) -> list[dict]:
    merged = []
    for note in notes:
        for item in note["extraction"].get("action_items", []):
            deadline = item.get("deadline_phrase")
            for existing in merged:
                same_deadline = (
                    not deadline or not existing["deadline_phrase"]
                    or words(deadline) == words(existing["deadline_phrase"])
                )
                if same_deadline and same_phrase(item["description"], existing["description"]):
                    existing["deadline_phrase"] = existing["deadline_phrase"] or deadline
                    if _KIND_RANK[item["kind"]] < _KIND_RANK[existing["kind"]]:
                        existing["kind"] = item["kind"]  # a promise made in any note stands
                    existing["source_notes"].append(note["note_id"])
                    existing["evidence"].append({"note_id": note["note_id"], "quote": item["evidence"]})
                    break
            else:
                merged.append({
                    "description": item["description"], "kind": item["kind"], "deadline_phrase": deadline,
                    "source_notes": [note["note_id"]],
                    "evidence": [{"note_id": note["note_id"], "quote": item["evidence"]}],
                })
    return merged


def _merge_requests(notes) -> list[dict]:
    merged = []
    for note in notes:
        for item in note["extraction"].get("customer_requests", []):
            for existing in merged:
                if same_phrase(item["text"], existing["text"]):
                    existing["source_notes"].append(note["note_id"])
                    existing["evidence"].append({"note_id": note["note_id"], "quote": item["evidence"]})
                    break
            else:
                merged.append({
                    "text": item["text"], "source_notes": [note["note_id"]],
                    "evidence": [{"note_id": note["note_id"], "quote": item["evidence"]}],
                })
    return merged


def _merge_budgets(notes) -> list[dict]:
    merged = []
    for note in notes:
        for text in note["extraction"].get("budget_statements", []):
            for existing in merged:
                if words(text) == words(existing["text"]):
                    existing["source_notes"].append(note["note_id"])
                    break
            else:
                merged.append({"text": text, "source_notes": [note["note_id"]]})
    return merged


def build_conversation(group: dict, event_id: int) -> dict:
    notes = group["notes"]
    contact_id = group["contact_id"]
    person_resolution = group.get("person_resolution")
    confident = [n for n in notes if _is_confident(n)]
    attached = [n["note_id"] for n in notes if not _is_confident(n)] if contact_id is not None else []

    if contact_id is not None:
        account_id = next((n["match"]["account_id"] for n in confident if n["match"]["account_id"] is not None), None)
    else:
        account_id = notes[0]["match"]["account_id"]

    follow_up = _follow_up_status([n["extraction"]["follow_up"] for n in notes])
    conflicts = detect_conflicts([
        {
            "note_id": n["note_id"],
            "actions": n["extraction"].get("action_items", []),
            "budgets": n["extraction"].get("budget_statements", []),
            "follow_up": n["extraction"]["follow_up"],
        }
        for n in notes
    ])

    reasons = []

    if contact_id is None and person_resolution is None:
        for n in notes:
            reasons.append(
                f"note {n['note_id']}: {n['match']['decision_reason']}"
            )
    reasons += [c["message"] for c in conflicts]
    if follow_up == "unclear":
        reasons.append("Follow-up status is unclear in every note of this conversation.")
    for n in notes:
        extraction = n["extraction"]
        listed = [r for r in extraction.get("review_reasons", [])
                  if not (r == FOLLOW_UP_UNCLEAR_REASON and follow_up != "unclear")]
        reasons += [f"note {n['note_id']}: {r}" for r in listed]
        if extraction.get("needs_human_review") and not extraction.get("review_reasons"):
            reasons.append(f"note {n['note_id']}: flagged for review by the extractor")

    facts = {
        "note_ids": [n["note_id"] for n in notes],
        "attached_by_context": attached,
        "follow_up": follow_up,
        "action_items": _merge_actions(notes),
        "customer_requests": _merge_requests(notes),
        "budget_statements": _merge_budgets(notes),
        "conflicts": conflicts,
        "review_reasons": reasons,
        "matches": [
            {"note_id": n["note_id"], "status": n["match"]["status"],
             "confidence": n["match"].get("confidence"), "decision_reason": n["match"]["decision_reason"]}
            for n in notes
        ],
        "person_resolution": person_resolution,
    }
    return {
        "event_id": event_id,
        "contact_id": contact_id,
        "account_id": account_id,
        "topic": next((n["extraction"]["conversation_topic"] for n in notes if n["extraction"].get("conversation_topic")), None),
        "followup_required": follow_up != "no",
        "has_conflict": bool(conflicts),
        "needs_human_review": bool(reasons),
        "note_ids": facts["note_ids"],
        "facts": facts,
    }


def build_conversations(notes: list[dict]) -> list[dict]:
    """notes may come from several events; conversations never span events."""
    by_event: dict = {}
    for note in notes:
        by_event.setdefault(note["event_id"], []).append(note)
    result = []
    for event_id in sorted(by_event):
        for group in group_notes(by_event[event_id]):
            result.append(build_conversation(group, event_id))
    return sorted(result, key=lambda c: (c["event_id"], c["note_ids"][0]))