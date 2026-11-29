"""Verify model output against the source note.

The model's answer is untrusted. Quotes, deadlines and budget phrases must appear
in the note (case, whitespace and curly quotes ignored), otherwise they are dropped
and the note is routed to human review. Names are kept but flagged, since silently
"fixing" a name is exactly the kind of invention we want to catch.
"""
import re

from .extraction_schema import NoteExtraction

_QUOTE_MAP = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_QUOTE_MAP)).strip().casefold()


def verify_extraction(extraction: NoteExtraction, source_text: str) -> NoteExtraction:
    source = _squash(source_text)

    def found(quote) -> bool:
        return bool(quote) and _squash(quote) in source

    data = extraction.model_copy(deep=True)
    problems: list[str] = []

    # Identity fields: keep the value, flag if it is not verbatim.
    for field in ("person_name", "company_name"):
        value = getattr(data, field)
        if value and not found(value):
            problems.append(
                f"verification: {field} '{value}' does not appear verbatim in the note (kept, please check)"
            )

    if data.role_title and not found(data.role_title):
        problems.append(f"verification: role_title '{data.role_title}' is not in the note; dropped")
        data.role_title = None

    kept_requests = []
    for request in data.customer_requests:
        if found(request.evidence):
            kept_requests.append(request)
        else:
            problems.append(
                f"verification: customer request '{request.text}' dropped, its evidence quote is not in the note"
            )
    data.customer_requests = kept_requests

    kept_budget = []
    for phrase in data.budget_statements:
        if found(phrase):
            kept_budget.append(phrase)
        else:
            problems.append(f"verification: budget statement '{phrase}' is not in the note; dropped")
    data.budget_statements = kept_budget

    kept_actions = []
    for item in data.action_items:
        if not found(item.evidence):
            problems.append(
                f"verification: action item '{item.description}' dropped, its evidence quote is not in the note"
            )
            continue
        if item.deadline_phrase and not found(item.deadline_phrase):
            problems.append(
                f"verification: deadline '{item.deadline_phrase}' for action '{item.description}' "
                "is not in the note; dropped"
            )
            item.deadline_phrase = None
        kept_actions.append(item)
    data.action_items = kept_actions

    if data.urgency is not None and not found(data.urgency_evidence):
        problems.append(f"verification: urgency '{data.urgency}' has no supporting quote in the note; dropped")
        data.urgency = None
        data.urgency_evidence = None
    elif data.urgency is None:
        data.urgency_evidence = None

    follow_up_flagged = False
    if data.follow_up == "no" and not found(data.follow_up_evidence):
        problems.append(
            "verification: follow-up was marked 'no' without a supporting quote in the note; set to unclear"
        )
        data.follow_up = "unclear"
        follow_up_flagged = True
    if data.follow_up == "unclear" and not follow_up_flagged:
        problems.append("verification: follow-up status is unclear")

    kept_evidence = []
    for entry in data.evidence:
        if found(entry.quote):
            kept_evidence.append(entry)
        else:
            problems.append(f"verification: evidence quote for '{entry.field}' is not in the note; dropped")
    data.evidence = kept_evidence

    if data.person_name is None:
        problems.append("verification: no person name found in the note")

    data.review_reasons = list(data.review_reasons) + problems
    data.needs_human_review = bool(extraction.needs_human_review or data.review_reasons)
    return data