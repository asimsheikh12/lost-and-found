"""Checks in code that don't trust the model or the person typing.

The redaction check (CAPSTONE_ARCHITECTURE.md section 7): a public field must never contain a
hidden detail, because hidden details are how a real owner proves the item is theirs.
"""

import re
from difflib import SequenceMatcher

_FILLER = {"a", "an", "the", "of", "on", "in", "with", "and", "its"}
FUZZY_RATIO = 0.85  # catches small spelling changes ("Sharma" vs "sharmaa")


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _FILLER]


def _close_together(hidden: list[str], public: list[str]) -> bool:
    """True if every hidden word is in one stretch of public words of the same length, in any
    order and allowing small spelling differences."""
    return any(
        all(
            any(SequenceMatcher(None, word, w).ratio() >= FUZZY_RATIO for w in stretch)
            for word in hidden
        )
        for start in range(len(public) - len(hidden) + 1)
        for stretch in [public[start : start + len(hidden)]]
    )


def leaks(public_text: str, hidden_value: str, detail_kind: str = "other") -> bool:
    """True if public_text gives away hidden_value or a telling part of it. It only sees shared
    words: a hint such as "which god is on the wallpaper?" needs a reader.
    evals/lostfound/datasets/leaks.jsonl has the cases it's tested on."""
    hidden, public = _words(hidden_value), _words(public_text)
    if not hidden:
        return False
    if any(c.isdigit() for c in hidden_value):  # "C203-3639716", "XXXX4821"
        number = "".join(hidden)
        if len(number) >= 4 and number in "".join(public):
            return True
    if detail_kind == "written_name" and len(hidden) <= 3:  # just a name: any part gives it away
        if any(len(w) >= 3 and w in public for w in hidden):
            return True
    # "a steel tiffin and gym clothes" is two things, and either one is a leak. A single word
    # ("a black and white photo") is too common to count by itself.
    things = [_words(part) for part in re.split(r",|\band\b", hidden_value)]
    return any(
        _close_together(words, public) for words in [hidden, *(t for t in things if len(t) >= 2)]
    )


def leaking_fields(public: dict[str, str | None], hidden: list[tuple[str, str]]) -> list[str]:
    """Names of the public fields that contain any hidden (detail_kind, value), in the order given.
    Places share words with surnames ("Lajpat Nagar"), so there only a whole name counts."""
    return [
        name
        for name, text in public.items()
        if text
        and any(
            leaks(text, value, "other" if name == "found_location" else kind)
            for kind, value in hidden
        )
    ]


def as_data(tag: str, text: str) -> str:
    """Someone else's words for a prompt, inside <tag>. Without their angle brackets they can't
    close the tag and go on as if they were our instructions. On one line they can't add
    an item to a numbered list."""
    return f"<{tag}>{' '.join(re.sub('[<>]', ' ', text).split())}</{tag}>"


def id_last4(text: str) -> str:
    """Only the last 4 digits of an ID number are ever stored (sections 5.7 and 10). Text
    without 4 digits is kept as typed, so a wrong answer stays wrong."""
    digits = re.sub(r"\D", "", text)
    return digits[-4:] if len(digits) >= 4 else text
