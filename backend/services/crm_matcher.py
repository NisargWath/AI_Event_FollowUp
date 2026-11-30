"""Deterministic CRM matching: rules plus RapidFuzz, no LLM involved.

Input: the person and company strings exactly as the extractor wrote them.
Output: a decision with a confidence, the top candidates and the reasons.
Gemini never picks or invents CRM records; it only supplies the strings.

confidence = name score x company factor
"""
import re
import unicodedata

from rapidfuzz import fuzz

AUTO_MATCH_THRESHOLD = 0.75
MIN_MARGIN = 0.15
FUZZY_NAME_FLOOR = 75    # fuzz.ratio between full names
FUZZY_TOKEN_FLOOR = 85   # fuzz.ratio between single words of company names
MAX_CANDIDATES = 3
_EPS = 1e-9

# name evidence
EXACT_NAME = 1.00
ALIAS_NAME = 0.90
INITIAL_NAME = 0.85
FIRST_NAME_ONLY = 0.75
FUZZY_NAME_WEIGHT = 0.85

# company factors
EXACT_COMPANY = 1.00
TOKEN_COMPANY = 0.95
NO_COMPANY = 0.90
UNKNOWN_COMPANY = 0.60
CONFLICTING_COMPANY = 0.35

_HONORIFICS = {"dr", "mr", "mrs", "ms", "miss", "prof", "shri", "smt", "sir"}
_LEGAL_SUFFIXES = {"pvt", "ltd", "private", "limited", "inc", "llp", "llc", "corp", "co"}


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return text.encode("ascii", "ignore").decode("ascii").casefold()


def _words(text: str) -> list[str]:
    text = _fold(text or "").replace("'", "")
    return re.sub(r"[^a-z0-9]+", " ", text).split()


def person_tokens(text) -> list[str]:
    return [w for w in _words(text) if w not in _HONORIFICS]


def company_tokens(text) -> list[str]:
    return [w for w in _words(text) if w not in _LEGAL_SUFFIXES]


# ---------- company ----------

def _company_label_match(note_tokens: list[str], label: str):
    tokens = company_tokens(label)
    if not tokens:
        return None
    if note_tokens == tokens:
        return "exact"
    # Every word must fuzzy-match a word of the label, and the FIRST word must match
    # the label's first word, so generic words like "Labs" or "Health" never match alone.
    if fuzz.ratio(note_tokens[0], tokens[0]) >= FUZZY_TOKEN_FLOOR and all(
        max(fuzz.ratio(word, other) for other in tokens) >= FUZZY_TOKEN_FLOOR
        for word in note_tokens[1:]
    ):
        return "token"
    return None


def match_company(company_text, accounts):
    """Best CRM account for a company string, or None (unknown or ambiguous)."""
    tokens = company_tokens(company_text)
    if not tokens:
        return None
    best = {}
    for account in accounts:
        for label in [account["name"], *account["aliases"]]:
            kind = _company_label_match(tokens, label)
            if kind is None:
                continue
            factor = EXACT_COMPANY if kind == "exact" else TOKEN_COMPANY
            if account["id"] not in best or factor > best[account["id"]][0]:
                best[account["id"]] = (factor, label)
    if not best:
        return None
    ranked = sorted(best.items(), key=lambda item: -item[1][0])
    if len(ranked) > 1 and ranked[0][1][0] == ranked[1][1][0]:
        return None  # two accounts fit equally well
    account_id, (factor, label) = ranked[0]
    return {"account_id": account_id, "factor": factor, "label": label}


# ---------- person ----------

def score_name(note_tokens: list[str], note_raw: str, contact: dict):
    """Best (score, method, reason) of the name evidence for one contact, or None."""
    best = None

    def consider(score, method, reason):
        nonlocal best
        if best is None or score > best[0]:
            best = (score, method, reason)

    full = person_tokens(contact["full_name"])

    if note_tokens == full:
        same = note_raw.strip().casefold() == contact["full_name"].strip().casefold()
        consider(EXACT_NAME, "exact" if same else "normalized", "full name matches")

    for alias in contact["aliases"]:
        if note_tokens == person_tokens(alias):
            consider(ALIAS_NAME, "alias", f"matches alias '{alias}'")

    if (
        len(note_tokens) == 2
        and len(note_tokens[1]) == 1
        and len(full) >= 2
        and note_tokens[0] == full[0]
        and full[-1].startswith(note_tokens[1])
    ):
        consider(INITIAL_NAME, "fuzzy", "first name and last initial match")

    if len(note_tokens) == 1 and full and note_tokens[0] == full[0]:
        consider(FIRST_NAME_ONLY, "fuzzy", "first name only")

    if len(note_tokens) >= 2 and full:
        ratio = fuzz.ratio(" ".join(note_tokens), " ".join(full))
        if ratio >= FUZZY_NAME_FLOOR:
            consider(
                round(FUZZY_NAME_WEIGHT * ratio / 100, 4),
                "fuzzy",
                f"similar full name (similarity {ratio:.0f})",
            )
    return best


def _company_factor(contact, note_company, company_match, accounts_by_id):
    if not note_company:
        return NO_COMPANY, "note names no company"
    if contact["account_id"] is None:
        return NO_COMPANY, "contact has no CRM account, company cannot be checked"
    if company_match is None:
        return UNKNOWN_COMPANY, f"company '{note_company}' matches no CRM account"
    if contact["account_id"] == company_match["account_id"]:
        kind = "matches" if company_match["factor"] == EXACT_COMPANY else "closely matches"
        return company_match["factor"], f"company {kind} the contact's account"
    their_account = accounts_by_id[contact["account_id"]]["name"]
    return CONFLICTING_COMPANY, f"note says '{note_company}' but the CRM has this contact at {their_account}"


# ---------- decision ----------

def _who(candidate: dict) -> str:
    if candidate["account_name"]:
        return f"{candidate['contact_name']} at {candidate['account_name']}"
    return candidate["contact_name"]


def match_person(person_name, company_name, accounts, contacts) -> dict:
    accounts_by_id = {a["id"]: a for a in accounts}
    note_company = (company_name or "").strip() or None
    company_match = match_company(note_company, accounts) if note_company else None
    company_account_id = company_match["account_id"] if company_match else None
    note_tokens = person_tokens(person_name)

    candidates = []
    for contact in contacts if note_tokens else []:
        evidence = score_name(note_tokens, person_name, contact)
        if evidence is None:
            continue
        name_score, method, name_reason = evidence
        factor, company_reason = _company_factor(contact, note_company, company_match, accounts_by_id)
        account = accounts_by_id.get(contact["account_id"])
        candidates.append({
            "contact_id": contact["id"],
            "contact_name": contact["full_name"],
            "account_id": contact["account_id"],
            "account_name": account["name"] if account else None,
            "confidence": round(name_score * factor, 4),
            "name_score": name_score,
            "company_factor": factor,
            "method": method,
            "reasons": [name_reason, company_reason],
        })
    candidates.sort(key=lambda c: (-c["confidence"], c["contact_id"]))
    shown = candidates[:MAX_CANDIDATES]

    company_account_name = accounts_by_id[company_account_id]["name"] if company_account_id else None

    if not candidates:
        if not note_tokens:
            reason = "The extraction has no person name."
        else:
            reason = f"No CRM contact matches the name '{person_name}'."
        if company_account_name:
            reason += f" The company matches {company_account_name}."
        return {
            "status": "no_match", "contact_id": None, "account_id": company_account_id,
            "confidence": 0.0, "match_method": "none", "decision_reason": reason,
            "company_account_id": company_account_id, "candidates": [],
        }

    top = candidates[0]
    runner = candidates[1] if len(candidates) > 1 else None
    problems = []

    if top["confidence"] < AUTO_MATCH_THRESHOLD - _EPS:
        problems.append(
            f"top confidence {top['confidence']:.2f} is below the {AUTO_MATCH_THRESHOLD:.2f} threshold"
        )
    if runner and top["confidence"] - runner["confidence"] < MIN_MARGIN - _EPS:
        problems.append(
            f"{_who(top)} ({top['confidence']:.2f}) and {_who(runner)} "
            f"({runner['confidence']:.2f}) are too close to call"
        )
    # Conflict guard: never auto-match a non-exact name when the exact name exists at another company.
    if top["name_score"] < EXACT_NAME:
        for other in candidates:
            if other["name_score"] == EXACT_NAME and other["company_factor"] == CONFLICTING_COMPANY:
                problems.append(
                    f"'{person_name}' matches {other['contact_name']} exactly, "
                    f"but at {other['account_name']}, not the company named in the note"
                )
                break

    if problems:
        reason = "Needs review: " + "; ".join(problems) + "."
        return {
            "status": "needs_review", "contact_id": None, "account_id": company_account_id,
            "confidence": top["confidence"], "match_method": top["method"],
            "decision_reason": reason, "company_account_id": company_account_id,
            "candidates": shown,
        }

    reason = f"Matched {top['contact_name']} ({'; '.join(top['reasons'])}), confidence {top['confidence']:.2f}"
    if runner:
        reason += f"; next best is {runner['contact_name']} at {runner['confidence']:.2f}"
    return {
        "status": "auto_matched", "contact_id": top["contact_id"], "account_id": top["account_id"],
        "confidence": top["confidence"], "match_method": top["method"],
        "decision_reason": reason + ".", "company_account_id": company_account_id,
        "candidates": shown,
    }