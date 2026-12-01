"""Hard checks on a drafted body, run in code after the model writes it.

The model may only restate the facts it was given. Anything else (a date, an amount, a
commitment nobody made, a deadline that was withheld) is a violation, and the draft is
rewritten once and then replaced by the deterministic template.
"""
import re

from .conversation_rules import words

MAX_PARAGRAPHS = 4
MAX_WORDS = 150

_WEEKDAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
_MONTHS = {
    "january", "february", "march", "april", "june", "july", "august", "september", "october",
    "november", "december", "jan", "feb", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
}
_TIME_WORDS = {
    "today", "tomorrow", "tonight", "yesterday", "soon", "shortly", "asap", "immediately", "eod",
    "day", "days", "week", "weeks", "weekend", "month", "months", "quarter", "quarters", "year",
    "years", "hour", "hours", "morning", "afternoon", "evening",
}
_TIME_TOKENS = _WEEKDAYS | _MONTHS | _TIME_WORDS
_RISKY = {
    "price", "prices", "pricing", "priced", "cost", "costs", "discount", "discounts", "budget", "budgets",
    "fee", "fees", "quote", "quotes", "quotation", "proposal", "proposals", "contract", "invoice",
    "payment", "payments", "offer", "offers", "rate", "rates", "free", "usd", "inr", "rs", "rupee",
    "rupees", "dollar", "dollars", "guarantee", "guaranteed",
}
_COMMITMENT = re.compile(
    r"\b(will|shall|i can|we can|i['\u2019]ll|we['\u2019]ll|i['\u2019]m going to|i am going to|going to|"
    r"would be (happy|glad|delighted) to|i['\u2019]d be (happy|glad) to|happy to|glad to|let me|"
    r"i promise|i guarantee|attached|attaching|enclosed)\b",
    re.IGNORECASE,
)
_GENERIC = {
    "i", "you", "your", "we", "our", "the", "a", "an", "to", "of", "and", "for", "with", "on", "in", "at",
    "by", "this", "that", "it", "as", "be", "is", "are", "will", "would", "can", "could", "shall", "ill",
    "id", "going", "happy", "let", "me", "my", "us", "send", "share", "email", "provide", "check",
    "revert", "arrange", "get", "back", "follow", "up", "please", "also", "then", "so", "if", "or",
    "from", "about", "have", "has", "had", "do", "does", "make", "sure", "over", "out", "into", "them",
}
_GREETING_OR_SIGNOFF = re.compile(r"^\s*(hi|hello|dear)\b|\b(regards|sincerely|cheers)\b|\[your name\]", re.IGNORECASE | re.MULTILINE)
_LINK_OR_CONTACT = re.compile(r"https?://|www\.|\S+@\S+")
_COMMON = set("""
about above after again against also always another anything asked aware because before being between
both could discussed during each either email event every following further glad great have having
here information interest interested know looking message mention mentioned might more most much need
needs noted other please provide regarding requested rather share should since some speak spoke
stopping sure thank thanks their them there these they think those through under until using very want
wanted wants well were what when where which while will with within without would yours yourself
""".split())


def _prefix(word: str) -> str:
    return word[:4]


def _fact_text(selected: dict, event_name: str) -> str:
    parts = [event_name]
    for p in selected["promises"]:
        parts.append(p["description"])
        if p["deadline"]:
            parts.append(p["deadline"])
    parts += [r["text"] for r in selected["requests"]]
    return " ".join(parts)


def _content_words(text: str) -> list[str]:
    return [
        w for w in words(text)
        if w not in _GENERIC and w not in _TIME_TOKENS and not w.isdigit() and len(w) >= 3
    ]


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def verify_body(paragraphs: list[dict], selected: dict, event_name: str) -> list[str]:
    """Return the violations of the hard rules (an empty list means the body may be used)."""
    problems: list[str] = []
    promise_by_id = {p["id"]: p for p in selected["promises"]}
    known_ids = set(promise_by_id) | {r["id"] for r in selected["requests"]}

    if not paragraphs:
        return ["the body has no paragraphs"]
    if len(paragraphs) > MAX_PARAGRAPHS:
        problems.append(f"the body has {len(paragraphs)} paragraphs; the limit is {MAX_PARAGRAPHS}")

    fact_words = set(words(_fact_text(selected, event_name)))
    fact_prefixes = {_prefix(w) for w in fact_words}
    fact_digits = set(re.findall(r"\d+", _fact_text(selected, event_name)))

    def supported(word: str) -> bool:
        return word in fact_words or (len(word) >= 4 and _prefix(word) in fact_prefixes)

    full_text = "\n".join(p["text"] for p in paragraphs)
    if len(full_text.split()) > MAX_WORDS:
        problems.append(f"the body has {len(full_text.split())} words; the limit is {MAX_WORDS}")
    if _GREETING_OR_SIGNOFF.search(full_text):
        problems.append("the body contains a greeting or sign-off; those are added separately")
    if _LINK_OR_CONTACT.search(full_text):
        problems.append("the body contains a link or an email address")

    for number, paragraph in enumerate(paragraphs, start=1):
        text, cites = paragraph["text"], paragraph["cites"]
        if not text.strip():
            problems.append(f"paragraph {number} is empty")
            continue
        if not cites:
            problems.append(f"paragraph {number} cites no fact")
        for cite in cites:
            if cite not in known_ids:
                problems.append(f"paragraph {number} cites '{cite}', which is not a given fact")

        cited_promises = [promise_by_id[c] for c in cites if c in promise_by_id]
        for sentence in _sentences(text):
            if not _COMMITMENT.search(sentence):
                continue
            if not cited_promises:
                problems.append(f"'{sentence}' makes a commitment, but paragraph {number} cites no promise")
                continue
            sentence_words = _content_words(sentence)
            backed = False
            for promise in cited_promises:
                promise_words = _content_words(promise["description"])
                if promise_words:
                    backed = any(_prefix(a) == _prefix(b) for a in sentence_words for b in promise_words)
                else:
                    backed = " ".join(words(promise["description"])) in " ".join(words(sentence))
                if backed:
                    break
            if not backed:
                problems.append(f"'{sentence}' commits to something that no cited promise says")

    seen: set[str] = set()
    for word in words(full_text):
        if word in seen:
            continue
        seen.add(word)
        if word in _TIME_TOKENS and word not in fact_words:
            problems.append(f"it mentions '{word}', which no fact gives")
        elif word in _RISKY and not supported(word):
            problems.append(f"it mentions '{word}', which no fact supports")
    for number in sorted(set(re.findall(r"\d+", full_text)) - fact_digits):
        problems.append(f"it contains the number '{number}', which no fact gives")
    return problems


def unsupported_terms(text: str, selected: dict, event_name: str) -> list[str]:
    """Soft check: longer words that appear in no fact and are not everyday email vocabulary."""
    fact_words = set(words(_fact_text(selected, event_name)))
    fact_prefixes = {_prefix(w) for w in fact_words}
    found = []
    for word in dict.fromkeys(words(text)):
        if len(word) < 5 or word in _COMMON or word in _GENERIC or word in _TIME_TOKENS:
            continue
        if word in fact_words or _prefix(word) in fact_prefixes:
            continue
        found.append(word)
    return found