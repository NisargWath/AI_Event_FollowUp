"""Pure logic for drafts: which facts a draft may use, and the parts of the email written by code.

Gemini only writes the middle paragraphs, from the facts chosen here. The greeting, opening
line, closing line and signature are always written by code, never by the model.
"""
import re

from .conversation_rules import same_phrase, words

PROMISE = "promised_to_customer"
_HONORIFICS = {"dr", "prof", "mr", "ms", "mrs"}
_RELATIVE_DEADLINE = re.compile(
    r"\b(today|tomorrow|tonight|this (week|weekend|month|quarter)|next (week|weekend|month|quarter)"
    r"|end of (the )?(week|month|quarter)|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.IGNORECASE,
)

OPENING = "It was good to speak with you at {event}."
CLOSING = "Please let me know if I have misunderstood anything above."
SIGNATURE = "Best regards,\n[Your name]"
SKELETON = "I wanted to follow up on our conversation."


def promise_phrase(description: str) -> str:
    """'Will send quote' -> 'send quote'; 'Send demo link' -> 'send demo link'."""
    text = re.sub(r"^\s*will\s+", "", description.strip(), flags=re.IGNORECASE)
    return text[:1].lower() + text[1:] if text else text


def _collapse_conflicting(promises: list[dict]):
    """Promises for the same action with different deadlines become one promise without a deadline."""
    merged, withheld = [], []
    for item in promises:
        for existing in merged:
            both = existing["deadline"] or existing["withheld_deadlines"]
            if (
                item["deadline"]
                and both
                and same_phrase(item["description"], existing["description"])
                and words(item["deadline"]) != words(existing["deadline"] or "")
            ):
                dates = existing["withheld_deadlines"] or [existing["deadline"]]
                existing["withheld_deadlines"] = dates + [item["deadline"]]
                existing["deadline"] = None
                existing["source_notes"] = sorted(set(existing["source_notes"]) | set(item["source_notes"]))
                break
        else:
            merged.append(item)
    for item in merged:
        if item["withheld_deadlines"]:
            withheld.append({
                "type": "deadline_conflict", "action": item["description"],
                "deadlines": item["withheld_deadlines"], "notes": item["source_notes"],
                "message": f"The deadline for '{item['description']}' differs between notes "
                           f"({', '.join(item['withheld_deadlines'])}), so the draft states none.",
            })
    return merged, withheld


def select_facts(facts: dict, event_date: str | None = None) -> dict:
    """The only facts a draft may use, plus what is kept out of the email for the rep."""
    promises = [
        {
            "description": a["description"], "deadline": a["deadline_phrase"],
            "withheld_deadlines": [], "source_notes": list(a["source_notes"]),
        }
        for a in facts["action_items"] if a["kind"] == PROMISE
    ]
    promises, withheld = _collapse_conflicting(promises)
    for i, p in enumerate(promises, start=1):
        p["id"] = f"P{i}"
    requests = [
        {"id": f"R{i}", "text": r["text"], "source_notes": list(r["source_notes"])}
        for i, r in enumerate(facts["customer_requests"], start=1)
    ]

    relative = [
        f"The deadline '{p['deadline']}' is relative to when the note was written"
        + (f" (event on {event_date})" if event_date else "")
        + "; check that it still applies."
        for p in promises if p["deadline"] and _RELATIVE_DEADLINE.search(p["deadline"])
    ]
    checklist = {
        "internal_todos": [
            {"description": a["description"], "deadline_phrase": a["deadline_phrase"], "source_notes": a["source_notes"]}
            for a in facts["action_items"] if a["kind"] == "internal_todo"
        ],
        "customer_todos": [
            {"description": a["description"], "deadline_phrase": a["deadline_phrase"], "source_notes": a["source_notes"]}
            for a in facts["action_items"] if a["kind"] == "customer_to_do"
        ],
        "budget_statements": [b["text"] for b in facts["budget_statements"]],
        "conflicts": [c["message"] for c in facts["conflicts"]],
        "relative_deadlines": relative,
    }
    return {"promises": promises, "requests": requests, "withheld": withheld, "checklist": checklist}


def greeting_name(contact_name: str | None, written_name: str | None) -> str | None:
    parts = (contact_name or written_name or "").split()
    if not parts:
        return None
    first = parts[0]
    if first.rstrip(".").casefold() in _HONORIFICS and len(parts) > 1:
        return f"{first.rstrip('.').capitalize()}. {parts[-1]}"
    return first


def template_paragraphs(selected: dict) -> list[dict]:
    """Deterministic body built only from the chosen facts (the fallback, and ?mode=template)."""
    paragraphs = []
    if selected["requests"]:
        lines = ["I noted the following from our conversation:"] + [f"- {r['text']}" for r in selected["requests"]]
        paragraphs.append({"text": "\n".join(lines), "cites": [r["id"] for r in selected["requests"]]})
    if selected["promises"]:
        sentences = []
        for p in selected["promises"]:
            sentence = f"I will {promise_phrase(p['description'])}"
            if p["deadline"]:
                sentence += f" ({p['deadline']})"
            sentences.append(sentence + ".")
        paragraphs.append({"text": "\n".join(sentences), "cites": [p["id"] for p in selected["promises"]]})
    if not paragraphs:
        paragraphs.append({"text": SKELETON, "cites": []})
    return paragraphs


def assemble_email(event_name: str, greeting: str | None, paragraphs: list[dict]) -> tuple[str, str]:
    salutation = f"Hi {greeting}," if greeting else "Hello,"
    parts = [salutation, OPENING.format(event=event_name), *[p["text"] for p in paragraphs], CLOSING, SIGNATURE]
    return f"Following up from {event_name}", "\n\n".join(parts)