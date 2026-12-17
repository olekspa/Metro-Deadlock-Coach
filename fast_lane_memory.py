"""Keep opening lane encounters separate from current positions."""

import re


def remember(data, board):
    t = board["clock"]
    lane = board.get("lane")
    if not lane or t > 480:
        return
    records = data.setdefault("opening_lanes", {})
    entry = records.setdefault(lane, dict(samples=0, last=-1, contacts={}))
    if t <= entry["last"]:
        return
    entry["samples"] += 1
    entry["last"] = t
    contacts=dict(board.get("confirmed", {}))
    for earlier in reversed(data.get("local_map",[])[-5:]):
        if (earlier["life"]==board["life"] and earlier["gap"]==board["gap"] and
                0<=t-earlier["clock"]<=3):
            for name,item in earlier.get("lane_seen",{}).items():
                if name not in entry["contacts"]:
                    contacts.setdefault(name,item)
    for n, h in contacts.items():
        if h["lane"] != lane or not 98 < h["y"] < 378:
            continue
        r = entry["contacts"].setdefault(
            n, dict(team=h["team"], first=t, close=0, seen=0)
        )
        r["last"] = t
        r["seen"] += 1
        r["close"] += int(h["together"])


def summary(data, t, roster):
    lanes = data.get("opening_lanes", {})
    if not lanes:
        return {}
    lane = max(lanes, key=lambda x: lanes[x]["samples"])
    e = lanes[lane]
    if e["samples"] < 3 or e["last"] > t:
        return {}
    out = dict(lane=lane, partners=[], opponents=[], allies=[], enemies=[])
    for n, r in e["contacts"].items():
        if roster.get(n) != r["team"] or r["last"] > t:
            continue
        ally = r["team"] == "ally"
        strong = r["close"] >= 1 and r["last"] - r["first"] >= 5 and r["seen"] >= 2
        key = (
            ("partners" if ally else "opponents")
            if strong
            else ("allies" if ally else "enemies")
        )
        out[key].append(n)
    return out


def answer(question, memory):
    q = " ".join(re.findall("[a-z]+", question.lower()))
    ally = bool(
        re.search(
            r"\b(?:(?:lane|life|line|laning) partners?|lane ?mates?|who (?:am i (?:laning|leaning|playing)|s|is) (?:with me|with)|who s in my lane with me|who is my partner)\b",
            q,
        )
    )
    enemy = bool(
        re.search(
            r"\b(?:lane opponents?|lane enem(?:y|ies)|my opponents?|who (?:am i|are we|i m) (?:laning|leaning|playing|fighting|up) against|who s against me|who is against me|who am i facing|who s my enemy)\b",
            q,
        )
    )
    if not (enemy or ally) or re.search(
        r"\b(?:how|why|where|should|tips|beat|counter|now)\b", q
    ):
        return
    facts = memory.get("opening_lane") or {}
    lane = facts.get("lane")
    if not lane:
        return
    names = []
    for side in ["partners", "allies"] if ally else ["opponents", "enemies"]:
        names.extend(
            n
            for n in facts.get(side, [])
            if memory.get("roster", {}).get(n) == ("ally" if ally else "enemy")
        )
    if not names or len(names) > 2 or (ally and enemy):
        return
    who = " and ".join(names)
    if ally:
        return (
            f"{who} laned with you on {lane}."
            if len(names) == 1 and names[0] in facts["partners"]
            else f"{who} showed with you on {lane}."
        )
    return (
        f"You faced {who} on {lane}."
        if all(n in facts["opponents"] for n in names)
        else f"{who} showed against you on {lane}."
    )


def track_tip(pending, board, tips):
    """Hold a confirmed matchup through brief occlusion or a busy audio queue."""
    lane = board["lane"]
    for name, h in {**board.get("lane_seen",{}), **board["confirmed"]}.items():
        if (
            board["clock"] <= 480
            and h["lane"] and (not lane or h["lane"] == lane)
            and h["team"] == "enemy"
            and 98 < h["y"] < 378
            and name in tips
        ):
            pending[name] = (
                board["clock"],
                board["life"],
                board["gap"],
                h["lane"],
                tips[name],
            )


def tip(pending, board, history, cooldown, now):
    for name, (clock, life, gap, lane, text) in list(pending.items()):
        if (
            not 0 <= board["clock"] - clock <= 24
            or life != board["life"]
            or gap != board["gap"]
            or (board["lane"] and lane != board["lane"])
        ):
            del pending[name]
            continue
        key = "lane-threat:" + name
        from fast_matchup import taught
        if taught(history, name) or any(a.get("topic") == "status:" + name for a in history):
            del pending[name]
            continue
        if now >= cooldown.get(key, 0) and board["lane"] == lane:
            return key, f"{name} showed on {lane}. {text}", 9
