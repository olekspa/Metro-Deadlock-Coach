"""Small offline objective cards. Sources are for maintainers, never fetched mid-match."""

import re

# https://deadlock.wiki/Walker
LANE = (
    "Guardian first, then the Walker in that lane. Check wave position and "
    "who can respond. Use only current confirmed structure status for calls. "
    "Pressure is not destruction. Missing icons prove nothing."
)
CARDS = (
    (r"\b(?:walkers?|guardians?|towers?)\b", "lane_structures", LANE),
    # https://deadlock.wiki/Spirit_Urn
    (
        r"\burns?\b",
        "urn",
        (
            "Escort the carrier to the opposite drop-off. Scout the handoff first. "
            "Stuns or enemy melee can force a drop. Do not assume a carrier or destination is visible."
        ),
    ),
    # https://deadlock.wiki/Rejuvenator
    (
        r"\b(?:mid ?boss|rejuv(?:enator)?|rejuve)\b",
        "rejuvenator",
        (
            "Killing Mid Boss does not secure the reward. Cover the landing and use heavy melee "
            "on the landed crystals. Watch for a steal."
        ),
    ),
    # https://deadlock.wiki/Sinner%27s_Sacrifice
    (
        r"\b(?:sinner(?:['\u2019]?s)?|sacrifice)\b",
        "sinners",
        (
            "Melee Sinner's Sacrifice for souls and permanent buffs. It deals damage back. "
            "Check health and wave first. A site marker alone does not confirm availability."
        ),
    ),
    # https://deadlock.wiki/Bridge_Buff
    (
        r"\b(?:bridge buffs?|power ?ups?)\b",
        "bridge",
        (
            "Bridge powerups grant temporary buffs. Check wave and nearby threats before leaving lane. "
            "Do not claim a buff is available without fresh evidence."
        ),
    ),
)


def select(question, memory):
    if question:
        return {
            key: text
            for pattern, key, text in CARDS
            if re.search(pattern, question, re.IGNORECASE)
        }
    for kind in ("walker_status", "guardian_status"):
        if any(
            row.get("status") in ("siege", "attacked", "low", "wave")
            for row in (memory.get(kind) or {}).values()
            if isinstance(row, dict)
        ):
            return {"lane_structures": LANE}
    return {}
