"""A stand-in passenger for run.py. Answers only what the assistant asks, and only from what the
case says they know. Rules, not a model: it costs no calls and answers the same way every time.

    uv run python evals/lostfound/passenger.py   checks the rules below
"""

import re

# What a question is about, and which facts answer it.
TOPICS = (
    (r"network|railway|which metro|operator", ("network",)),
    (r"\bwhere\b|station|\bline\b|\btrain\b|coach|platform|location", ("place",)),
    (r"\bwhen\b|\bday\b|\bdate\b|what time", ("day",)),
    (r"what (did|item|type|kind|sort)|(type|kind|sort) of|what is it\b", ("what",)),
    (r"colou?r", ("colour",)),
    (r"brand|\bmake\b|company|manufacturer", ("brand",)),
    (r"look like|describe|size|material|pattern|\bcase\b|\bcover\b", ("looks",)),
    (r"inside|contain|contents|\bname\b|wallpaper|lock screen|digits", ("detail",)),
    (r"mark|sticker|special|differen|distinct|distinguish|unique|feature|stand out|identif"
     r"|anything else|other detail|damage", ("looks", "detail")),
)  # fmt: skip


def answer(reply: str, facts: dict[str, str]) -> str:
    """`facts` has every name in TOPICS except, when they don't know it, the brand."""
    asked = " ".join(re.findall(r"[^.!?\n]*\?", reply)).lower()
    wanted = [f for pattern, names in TOPICS if re.search(pattern, asked) for f in names]
    if wanted:
        return ". ".join(facts.get(f, f"I don't remember the {f}") for f in dict.fromkeys(wanted))
    if re.search(r"yours|(any|one) of (these|them)|your item", asked):
        # Even for the right one: the chat goes on, so its report can be compared with the form's.
        return "I can't tell from this, let's carry on with the report"
    return "I'm not sure"


if __name__ == "__main__":
    known = {"network": "N", "place": "P", "day": "D", "what": "W", "colour": "C", "looks": "L"}
    known["detail"] = "X"
    for question, expected in {
        "Which network did you lose it on?": "N",
        "I've noted the colour. Where did you lose it?": "P",
        "What colour is it, and what brand?": "C. I don't remember the brand",
        "Does it have any marks or stickers?": "L. X",
        "What kind of bag is it?": "W",
        "Which day was that?": "D",
        "Is one of these yours?": "I can't tell from this, let's carry on with the report",
        "Do you like trains?": "I'm not sure",
    }.items():
        assert answer(question, known) == expected, (question, answer(question, known))
    print("ok")
