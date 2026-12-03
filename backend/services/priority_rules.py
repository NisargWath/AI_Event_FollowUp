"""Explainable, rule-based priority for a conversation. Pure functions, no clock, no LLM.

Every point comes from something written in the notes or stored in the CRM, and every point
is listed with its reason. Deadlines are never converted to dates or compared with today: a
phrase is only classified as imminent, dated or far.
"""
import re

from .conversation_rules import polarity
from .draft_builder import select_facts

URGENCY_POINTS = {"high": 30, "medium": 15, "low": -10}
STAGE_POINTS = {"Negotiation": 15, "Proposal": 10, "Qualification": 5, "Discovery": 3}
PROMISE_WITH_DEADLINE = {"imminent": 25, "dated": 20, "far": 8}
PROMISE_WITHOUT_DEADLINE = 10
TODO_WITH_DEADLINE = {"imminent": 12, "dated": 10, "far": 4}
TODO_WITHOUT_DEADLINE = 3
PROMISE_POINTS_EACH, PROMISE_POINTS_CAP = 6, 12
REQUEST_POINTS_EACH, REQUEST_POINTS_CAP = 3, 9
CUSTOMER_DEADLINE_POINTS = 12
NEGATIVE_BUDGET_POINTS = -10
HIGH_AT, MEDIUM_AT = 50, 25

_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
_DATED = re.compile(
    rf"\b\d{{1,2}}\s*(st|nd|rd|th)?\s*{_MONTH}\b|\b{_MONTH}\s*\d{{1,2}}\b|\b\d{{1,2}}[/-]\d{{1,2}}([/-]\d{{2,4}})?\b",
    re.IGNORECASE,
)
_IMMINENT = re.compile(
    r"\b(today|tomorrow|tonight|asap|immediately|this (week|weekend)|next week|end of (the )?week"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.IGNORECASE)
_FAR = re.compile(r"\b(next|this) (month|quarter|year)\b|\bend of (the )?(month|quarter|year)\b", re.IGNORECASE)


def _stated_kind(text: str):
    """'far' | 'dated' | 'imminent' when the text contains a time reference, else None."""
    if _FAR.search(text):
        return "far"
    if _DATED.search(text):
        return "dated"
    if _IMMINENT.search(text):
        return "imminent"
    return None


def classify_deadline(phrase: str | None) -> str | None:
    """'imminent' | 'dated' | 'far' for a deadline phrase, None when there is none."""
    if not phrase:
        return None
    return _stated_kind(phrase) or "far"  # a phrase we do not recognise is treated as not urgent


def tier_of(score: int, followup_required: bool) -> str:
    if not followup_required:
        return "none"
    if score >= HIGH_AT:
        return "high"
    if score >= MEDIUM_AT:
        return "medium"
    return "low"


def best_open_stage(opportunities: list[dict]):
    ranked = [o for o in opportunities if o.get("stage") in STAGE_POINTS]
    return max(ranked, key=lambda o: STAGE_POINTS[o["stage"]]) if ranked else None


def score_conversation(facts: dict, followup_required: bool, urgencies: list[dict],
                       opportunities: list[dict]) -> dict:
    """urgencies: [{"note_id", "urgency", "evidence"}] from the extractions of the conversation's notes."""
    if not followup_required:
        return {"score": 0, "tier": "none", "factors": [],
                "reason": "No follow-up is needed, so it is not queued."}

    factors: list[dict] = []

    def add(points: int, text: str):
        factors.append({"points": points, "reason": text})

    # 1. explicit urgency written in a note (quote-backed by the extractor); the strongest one counts
    stated = [u for u in urgencies if u["urgency"] in URGENCY_POINTS and u.get("evidence")]
    for level in ("high", "medium", "low"):
        hit = next((u for u in stated if u["urgency"] == level), None)
        if hit:
            add(URGENCY_POINTS[level], f"Urgency '{level}' stated in note {hit['note_id']}: \"{hit['evidence']}\"")
            break

    # The same view of the facts that drafts use: one promise per action (conflicting deadlines merged)
    selected = select_facts(facts)
    promises, requests = selected["promises"], selected["requests"]
    todos = selected["checklist"]["internal_todos"]

    # 2. time pressure: the strongest deadline among promises and the rep's own to-dos
    candidates = []
    for p in promises:
        phrases = [p["deadline"]] if p["deadline"] else p["withheld_deadlines"]
        kinds = [k for k in (classify_deadline(d) for d in phrases) if k]
        kind = max(kinds, key=lambda k: PROMISE_WITH_DEADLINE[k], default=None)
        points = PROMISE_WITH_DEADLINE[kind] if kind else PROMISE_WITHOUT_DEADLINE
        label = "Promise" if not kind else f"Promise with a {kind} deadline"
        shown = " / ".join(phrases)
        candidates.append((points, f"{label}: {p['description']}" + (f" ('{shown}')" if shown else "")))
    for todo in todos:
        kind = classify_deadline(todo["deadline_phrase"])
        points = TODO_WITH_DEADLINE[kind] if kind else TODO_WITHOUT_DEADLINE
        label = "Your to-do" if not kind else f"Your to-do with a {kind} deadline"
        phrase = f" ('{todo['deadline_phrase']}')" if todo["deadline_phrase"] else ""
        candidates.append((points, f"{label}: {todo['description']}{phrase}"))
    if candidates:
        points, text = max(candidates, key=lambda c: c[0])
        add(points, text)

    # 3. how much was promised and asked
    if promises:
        add(min(PROMISE_POINTS_CAP, PROMISE_POINTS_EACH * len(promises)),
            f"{len(promises)} promise(s) made to the customer")
    if requests:
        add(min(REQUEST_POINTS_CAP, REQUEST_POINTS_EACH * len(requests)),
            f"{len(requests)} customer request(s)")
    timed = next((r for r in requests if _stated_kind(r["text"]) in ("dated", "imminent")), None)
    if timed:
        add(CUSTOMER_DEADLINE_POINTS, f"The customer stated their own deadline: \"{timed['text']}\"")

    # 4. the account's most advanced open opportunity (account-level, not matched to this topic;
    #    the opportunity value is deliberately not used)
    best = best_open_stage(opportunities)
    if best:
        add(STAGE_POINTS[best["stage"]],
            f"The account has an open opportunity in {best['stage']}: {best['name']} (account-level)")

    # 5. a negative budget signal
    for budget in selected["checklist"]["budget_statements"]:
        negated, _ = polarity(budget)
        if negated:
            add(NEGATIVE_BUDGET_POINTS, f"Budget signal against urgency: \"{budget}\"")
            break

    score = sum(f["points"] for f in factors)
    tier = tier_of(score, followup_required)
    top = sorted(factors, key=lambda f: -abs(f["points"]))[:3]
    reason = f"{tier.capitalize()} ({score}): " + "; ".join(f"{f['points']:+d} {f['reason']}" for f in top)
    return {"score": score, "tier": tier, "factors": factors, "reason": reason}