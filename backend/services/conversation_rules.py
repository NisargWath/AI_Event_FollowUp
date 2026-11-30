"""Pure rules for merging the facts of several notes and finding contradictions."""
import re

from rapidfuzz import fuzz

SAME_PHRASE_FLOOR = 85
_NEGATIONS = {"not", "no", "never", "cannot", "cant", "isnt", "hasnt", "dont", "wont", "without"}
_HEDGES = {"yet"}
_MAGNITUDES = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6,
               "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "cr": 1e7, "crore": 1e7, "crores": 1e7}
_CURRENCIES = {"usd": "USD", "$": "USD", "dollar": "USD", "dollars": "USD",
               "inr": "INR", "rs": "INR", "\u20b9": "INR", "rupee": "INR", "rupees": "INR"}
_AMOUNT = re.compile(
    r"(?P<pre>usd|inr|rs\.?|\$|\u20b9)?\s*(?P<num>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<mag>k|thousand|mn|million|m|lakhs?|lacs?|crores?|cr)?\b\s*(?P<post>usd|inr|rs|dollars?|rupees?)?",
    re.IGNORECASE,
)


def words(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").casefold().replace("'", "")).split()


def same_phrase(a, b) -> bool:
    ta, tb = words(a), words(b)
    if not ta or not tb:
        return False
    if min(len(ta), len(tb)) < 2:
        return ta == tb
    return fuzz.token_set_ratio(" ".join(ta), " ".join(tb)) >= SAME_PHRASE_FLOOR


def amounts(text):
    """(value, currency|None) for numbers that carry a currency or a magnitude (35k, 2 lakh, $500)."""
    found = []
    for m in _AMOUNT.finditer(text or ""):
        mag, pre, post = m.group("mag"), m.group("pre"), m.group("post")
        if not (mag or pre or post):
            continue  # a bare number such as "20 Dec" is not an amount
        value = float(m.group("num").replace(",", "")) * _MAGNITUDES.get((mag or "").casefold(), 1)
        cur = (pre or post or "").casefold().rstrip(".")
        found.append((value, _CURRENCIES.get(cur)))
    return found


def polarity(text):
    """(is_negated, core_words) with negations and hedges removed."""
    toks = words(text)
    negated = any(t in _NEGATIONS for t in toks)
    return negated, [t for t in toks if t not in _NEGATIONS and t not in _HEDGES]


def detect_conflicts(items_by_note: list[dict]) -> list[dict]:
    """items_by_note: [{"note_id", "actions": [...], "budgets": [str], "follow_up": str}] in note order."""
    conflicts = []
    for i, a in enumerate(items_by_note):
        for b in items_by_note[i + 1:]:
            for x in a["actions"]:
                for y in b["actions"]:
                    dx, dy = x.get("deadline_phrase"), y.get("deadline_phrase")
                    if dx and dy and words(dx) != words(dy) and same_phrase(x["description"], y["description"]):
                        conflicts.append({
                            "type": "deadline_mismatch", "notes": [a["note_id"], b["note_id"]],
                            "message": f"The deadline differs for '{x['description']}': '{dx}' (note {a['note_id']}) vs '{dy}' (note {b['note_id']}).",
                        })
            for x in a["budgets"]:
                for y in b["budgets"]:
                    ax, ay = amounts(x), amounts(y)
                    if ax and ay and not (set(ax) & set(ay)):
                        conflicts.append({
                            "type": "budget_amount_mismatch", "notes": [a["note_id"], b["note_id"]],
                            "message": f"Budget amounts differ: '{x}' (note {a['note_id']}) vs '{y}' (note {b['note_id']}).",
                        })
                        continue
                    nx, cx = polarity(x)
                    ny, cy = polarity(y)
                    if nx != ny and len(cx) >= 2 and len(cy) >= 2 and fuzz.token_set_ratio(" ".join(cx), " ".join(cy)) >= SAME_PHRASE_FLOOR:
                        conflicts.append({
                            "type": "budget_polarity_mismatch", "notes": [a["note_id"], b["note_id"]],
                            "message": f"Budget status contradicts itself: '{x}' (note {a['note_id']}) vs '{y}' (note {b['note_id']}).",
                        })
    yes = [n["note_id"] for n in items_by_note if n["follow_up"] == "yes"]
    no = [n["note_id"] for n in items_by_note if n["follow_up"] == "no"]
    if yes and no:
        conflicts.append({"type": "follow_up_mismatch", "notes": yes + no,
                          "message": f"Some notes say follow up (notes {yes}), others say do not (notes {no})."})
    return conflicts