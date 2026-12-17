"""Match-scoped team identity. Never infer a hero's side from their location."""
from collections import Counter
import re

PROMPT = """Read the two six-portrait groups flanking the top clock. Return left
and right as six hero names each, in screen order, empty string for each unclear
slot including obscured dead heroes. Use the portraits only, independently of
prior answers and map icons. The same hero cannot occupy two slots. Use exact
catalog spelling. If a verified roster is supplied use it for team membership,
never as evidence of location. Do not switch teams based on map half or proximity."""


def slots(result, heroes):
    raw = [result.get(k) for k in ("left_team", "right_team")]
    if not all(isinstance(side, list) and len(side) == 6 for side in raw):
        return []
    names = raw[0] + raw[1]
    counts = Counter(n for n in names if isinstance(n, str))
    return [n if isinstance(n, str) and n in heroes and counts[n] == 1 else "" for n in names]


def record(data, clock, names):
    if not names or len(names) != 12:
        return
    reads = data.setdefault("portrait_reads", [])
    if reads and clock - reads[-1]["clock"] < 3:
        return
    reads.append(dict(clock=clock, slots=names))
    del reads[:-6]


def teams(data):
    if data.get("local_slots"):
        own = data.get("locked_hero")
        return {n: ("self" if n == own else "ally" if i < 6 else "enemy")
                for i,n in enumerate(data["local_slots"]) if n and data["local_slots"].count(n)==1}
    own = data.get("controlled_hero")
    if not own:
        return {}
    confirmed = []
    for col in zip(*(item["slots"] for item in data.get("portrait_reads", []))):
        seen = [n for n in col if n]
        confirmed.append(seen[-1] if len(seen) >= 2 and seen[-1] == seen[-2] else "")
    if confirmed.count(own) != 1:
        return {}
    side = confirmed.index(own) // 6
    return {n: ("self" if n == own else "ally" if i // 6 == side else "enemy")
            for i, n in enumerate(confirmed) if n and confirmed.count(n) == 1}


def local_read(data, result, clock):
    slots = result.get("slots", [])
    if len(slots) != 12 or not any(slots):
        return
    # A marginal strip portrait alone is never enough. Require repeat visual
    # agreement from a separate minimap marker on the correct team.
    if result.get("candidates"):
        from fast_matchup import TIPS
        slots = list(slots)
        for idx, (hero, score, margin) in result["candidates"].items():
            i = int(idx)
            if not 0 <= i < 12 or slots[i] or hero not in TIPS or hero in slots:
                continue
            sides = {h["team"] for h in result.get("icons", []) if h["hero"] == hero}
            if score >= .64 and margin >= .095 and sides == {"ally" if i < 6 else "enemy"}:
                slots[i] = hero
    reads = data.setdefault("local_reads", [])
    if reads and clock <= reads[-1]["clock"]:
        return
    reads.append(dict(clock=clock, slots=slots, highlight=result.get("highlight")))
    del reads[:-8]
    stable = data.setdefault("local_slots", [""]*12)
    for i in range(12):
        names = [r["slots"][i] for r in reads if r["slots"][i]]
        if len(names)>=2 and names[-1] == names[-2] and not stable[i] and names[-1] not in stable:
            stable[i] = names[-1]
    if not data.get("locked_hero"):
        markers = [r["highlight"] for r in reads if type(r["highlight"]) is int and 0<=r["highlight"]<6]
        if len(markers)>=2 and markers[-1]==markers[-2] and stable[markers[-1]]:
            data["locked_hero"] = stable[markers[-1]]
    if data.get("locked_hero"):
        data["controlled_hero"] = data["locked_hero"]
    else:
        data.pop("controlled_hero", None)


def compatible(item, roster):
    if item["team"] == "self" and not item["hero"]:
        return True
    return roster.get(item["hero"]) == item["team"]


def team_answer(question, roster):
    q = " ".join(re.findall(r"[a-z]+", question.lower()))
    if not roster:
        return None
    if q in ("who is on my team", "who s on my team", "who are my teammates",
             "who are our enemies", "who is on the enemy team", "who s on the enemy team"):
        enemy = "enem" in q
        names = [name for name, side in roster.items() if side == ("enemy" if enemy else "ally")]
        if names:
            return ("Confirmed enemies" if enemy else "Confirmed teammates") + " include " + ", ".join(names) + "."
    for name, side in roster.items():
        hero = " ".join(re.findall(r"[a-z]+", name.lower()))
        if re.fullmatch(r"is " + re.escape(hero) + r" (?:on (?:my|our|their|the enemy) team|an enemy|an ally|friendly)", q):
            return {"self": f"You're {name}.", "ally": f"{name} is on your team.",
                    "enemy": f"{name} is on the enemy team."}[side]
