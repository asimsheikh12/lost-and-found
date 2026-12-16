"""The redaction check (CAPSTONE_ARCHITECTURE.md section 7): a public field must never contain a
hidden detail, because hidden details are how a real owner proves the item is theirs.
"""

import re
from difflib import SequenceMatcher

_FILLER = {"a", "an", "the", "of", "on", "in", "with", "and"}
FUZZY_RATIO = 0.85  # catches small spelling changes ("Priya Sharma" vs "priya sharmaa")


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _FILLER]


def leaks(public_text: str, hidden_value: str) -> bool:
    """True if hidden_value appears in public_text, ignoring case, punctuation, filler words and
    small spelling differences."""
    hidden, public = _words(hidden_value), _words(public_text)
    if not hidden:
        return False
    target = " ".join(hidden)
    for start in range(len(public) - len(hidden) + 1):
        window = " ".join(public[start : start + len(hidden)])
        if SequenceMatcher(None, window, target).ratio() >= FUZZY_RATIO:
            return True
    return False


def leaking_fields(public: dict[str, str | None], hidden_values: list[str]) -> list[str]:
    """Names of the public fields that contain any hidden value, in the order given."""
    return [
        name
        for name, text in public.items()
        if text and any(leaks(text, value) for value in hidden_values)
    ]


def id_last4(text: str) -> str:
    """Only the last 4 digits of an ID number are ever stored (sections 5.7 and 10). Text
    without 4 digits is kept as typed, so a wrong answer stays wrong."""
    digits = re.sub(r"\D", "", text)
    return digits[-4:] if len(digits) >= 4 else text
