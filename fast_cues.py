"""Immediate response to an explicit push decision at the observer's danger threshold."""

import re

from fast_scene import eligible

CALL = "Back off and heal."


def urgent(question, state):
    hp = (state.get("observation") or {}).get("hp")
    return (
        eligible(state)
        and type(hp) is int
        and 0 < hp <= 100
        and not re.search(
            r"\b(?:if|hypothetically|usually|earlier|next time|last game|why)\b",
            question,
            re.IGNORECASE,
        )
        and bool(
            re.search(
                r"\b(?:should i|can i|do i) (?:still |keep )?(?:push|fight|dive|chase|go in)\b",
                question,
                re.IGNORECASE,
            )
        )
    )


def warm(render):
    return next(render({"level": 2, "text": CALL}))
