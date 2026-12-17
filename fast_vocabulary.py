"""Local Whisper hints. Only the current verified roster can supply extra names."""

import re

from fast_matchup import TIPS
from fast_roster import teams

DEFAULT_STT = "base.en"
GENERAL = (
    "Deadlock. "
    + ", ".join(TIPS)
    + ". Souls, Walker, Guardian, bridge buff, lane partner, Sinner's Sacrifice, urn, parry, gank."
)


def vocabulary(memory=None):
    if memory is None:
        return GENERAL
    with memory.lock:
        if memory.rollback is not None:
            return GENERAL
        roster = teams(memory.data)
    parts = []
    for side, label in (("self", "Playing"), ("ally", "Allies"), ("enemy", "Enemies")):
        names = [n for n, role in roster.items() if role == side and n in TIPS]
        if names:
            parts.append(label + ": " + ", ".join(names) + ".")
    return " ".join([GENERAL, *parts])


def normalize_question(text):
    """Repair narrow Whisper fragments before intent routing, never assign a side."""
    text = re.sub(r"(?i)\b(?:life|line) partner\b", "lane partner", text)
    if re.fullmatch(r"(?i)who(?: is|'s) my late(?:[ -]book)? partner[.?!]?", text):
        return "Who is my lane partner?"
    match = re.fullmatch(
        r"(?i)(?:is |it's )?(.+?)[, ]+(?:on )?(my|our|their) team[.?!]?", text
    )
    if match:
        for name in TIPS:
            if match[1].casefold() == name.casefold():
                return f"Is {name} on {match[2].lower()} team?"
    return text
