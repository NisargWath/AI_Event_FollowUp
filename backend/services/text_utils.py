"""Text normalization and note splitting.

Normalization is intentionally conservative: it removes invisible/mechanical
noise only. It never expands abbreviations, fixes spelling or changes case,
so the cleaned text stays faithful to what the rep wrote (needed later for
evidence traceability).
"""
import re
import unicodedata

_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
# Control characters except \t (9) and \n (10); \r is converted before this runs.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SEPARATOR_LINE = re.compile(r"(?m)^[ \t]*---[ \t]*$")


def normalize_text(raw: str) -> str:
    text = unicodedata.normalize("NFC", raw)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u2028", "\n").replace("\u2029", "\n")
    text = text.translate(_ZERO_WIDTH).replace("\u00a0", " ")
    text = _CONTROL.sub("", text)
    text = text.replace("\t", " ")
    lines = [re.sub(r" {2,}", " ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_notes(text: str) -> list[str]:
    """Split a text blob into notes on lines that contain only '---'.

    Without a separator the whole text is one note. Empty chunks are dropped
    and outer whitespace of each chunk is trimmed.
    """
    pieces = _SEPARATOR_LINE.split(text)
    return [piece.strip() for piece in pieces if piece.strip()]