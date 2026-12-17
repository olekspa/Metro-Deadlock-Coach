"""Match-local, evidence-gated calls from the minimap. No inference or audio here."""

import math

import fast_board_lines as lines


def distance(a, b):
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def record(data, frame, result, roster):
    """Two distinct observations in the same life. Never promote stale contacts."""
    t = frame["clock"]
    history = data.setdefault("local_map", [])
    if history and t <= history[-1]["clock"]:
        return
    prior = [
        s
        for s in history[-4:]
        if 0 < t - s["clock"] <= 4
        and s["life"] == frame["life"]
        and s["gap"] == frame["gap"]
    ]
    pos = frame.get("position")
    current = {
        h["hero"]: h
        for h in result.get("icons", [])
        if roster.get(h["hero"]) == h["team"] and h["team"] in ("ally", "enemy")
    }
    # During an overlap the marker can cover one outer rail. Use only
    # previously corroborated rail colors, and only on the straight section.
    anchors=result.get("anchors",{})
    for n,h in current.items():
        if h["lane"] or not 205<=h["y"]<=305:
            continue
        anchor=406 if 428<=h["x"]<=475 else 140 if 74<=h["x"]<=110 else None
        if not anchor:
            continue
        votes=[color for a in [anchors]+[v.get("anchors",{}) for v in prior]
               for color in ("green","yellow") if anchor in a.get(color,[])]
        if len(votes)>=2 and len(set(votes))==1:
            current[n]=dict(h,lane=votes[0])
    confirmed = {}
    for name, h in current.items():
        for prev in reversed(prior):
            old = prev["raw"].get(name)
            if not old or old["team"] != h["team"] or distance(old, h) > 65:
                continue
            near = bool(
                pos
                and prev["pos"]
                and distance(pos, h) <= 75
                and distance(prev["pos"], old) <= 75
            )
            lane = h["lane"] if h["lane"] == old["lane"] else None
            confirmed[name] = dict(
                h,
                near=near,
                lane=lane,
                together=bool(
                    near and lane and lane == pos["lane"] == prev["pos"]["lane"]
                ),
            )
            break
    lane = pos and pos.get("lane")
    stable = (
        lane
        if lane and any((s["pos"] or {}).get("lane") == lane for s in prior)
        else None
    )
    upgrade = result.get("upgrade") is True
    persistent = bool(
        upgrade and len(prior) >= 2 and all(v.get("upgrade") for v in prior[-2:])
    )
    alerts = result.get("alerts", [])
    # A short pulse may vanish between samples. Require the same friendly
    # structure at that coordinate in a previous read, not two full pulses.
    pressure = [
        color
        for color in alerts
        if any(
            (
                color in s["alerts"]
                or (
                    result.get("anchors", {}).get(color)
                    and s.get("anchors", {}).get(color) == result["anchors"][color]
                )
            )
            for s in prior
        )
    ]
    # Separated readings can establish a historical lane sighting only.
    # Never promote these to a live nearby contact or an assigned matchup.
    lane_seen={}
    for name,h in current.items():
        if name in confirmed or not h["lane"] or h["team"]!="enemy":
            continue
        for old in reversed(history[-8:]):
            other=old["raw"].get(name)
            if (other and old["life"]==frame["life"] and old["gap"]==frame["gap"]
                    and 4<t-old["clock"]<=8 and other["lane"]==h["lane"]
                    and other["team"]=="enemy" and distance(h,other)<=32):
                lane_seen[name]=dict(h,together=False,near=False)
                break
    history.append(
        {
            "clock": t,
            "life": frame["life"],
            "gap": frame["gap"],
            "pos": pos,
            "lane": stable,
            "raw": current,
            "confirmed": confirmed,
            "lane_seen":lane_seen,
            "upgrade": upgrade,
            "persistent_upgrade": persistent,
            "alerts": alerts,
            "anchors": result.get("anchors", {}),
            "pressure": pressure,
        }
    )
    del history[:-64]
    return history[-1]


def snapshot(data, state):
    t = state["observation"]["clock"]
    seen = {}
    for s in reversed(data.get("local_map", [])):
        age = t - s["clock"]
        if (
            age < 0
            or age > 30
            or s["life"] != state["events"]
            or s["gap"] != state["gaps"]
        ):
            continue
        for name, h in s["confirmed"].items():
            seen.setdefault(
                name,
                {
                    "hero": name,
                    "team": h["team"],
                    "zone": h["zone"],
                    "near_at_sighting": h["near"],
                    "same_lane_at_sighting": h["together"],
                    "lane": h["lane"],
                    "clock": s["clock"],
                    "age_s": age,
                },
            )
    return list(seen.values())


def choose(board, tips, heard, cooldown, now, varied):
    people = board["confirmed"]
    enemies = [n for n, h in people.items() if h["near"] and h["team"] == "enemy"]
    partners = [n for n, h in people.items() if h["together"] and h["team"] == "ally"]
    lane = board["lane"]

    def ready(key, seconds):
        return now >= cooldown.get(key, 0) and not any(
            a.get("topic") == key and type(a.get("clock")) is int and 0 <= board["clock"] - a["clock"] < seconds
            for a in heard
        )

    if len(enemies) >= 2 and ready("radar:pair", 45):
        return (
            "radar:pair",
            varied(
                (
                    f"{enemies[0]} and {enemies[1]} nearby. Keep an exit, bro.",
                    f"Check {enemies[0]} and {enemies[1]}. Cut one angle before you fight.",
                ),
                heard,
            ),
            45,
        )
    for n, h in people.items():
        if (
            h["team"] == "enemy"
            and h["y"] >= 405
            and 175 <= h["x"] <= 335
            and ready("radar:base", 45)
        ):
            return (
                "radar:base",
                varied(lines.base(n), heard),
                45,
            )
    for color, target in board.get("structure_alerts", []):
        key = f"defense:{color}:{target}"
        if ready(key,30):
            from fast_defense import lines as defense_lines
            return key, varied(defense_lines(color,target,"unknown"),heard),30
    for color in board["pressure"]:
        if any(lane == color for lane, _ in board.get("structure_alerts", [])):
            continue
        key = "radar:pressure:" + color
        if ready(key, 55):
            return (
                key,
                varied(
                    lines.pressure(color),
                    heard,
                ),
                55,
            )
    for n in enemies:
        key = "radar:enemy:" + n
        if not ready(key, 120) or any(
            a.get("topic") in ("matchup:" + n, "lane-threat:" + n) for a in heard
        ):
            continue
        from fast_matchup import taught
        if board["clock"] > 120 or taught(heard, n):
            continue
        return key, varied(lines.threat(n, tips.get(n)), heard), 120
    for n, h in people.items():
        color = h["lane"]
        if h["team"] != "enemy" or not color or h["y"] < 275 or h["near"]:
            continue
        key = "radar:deep:" + color
        if ready(key, 65):
            return (
                key,
                varied(
                    lines.deep(n, color),
                    heard,
                ),
                65,
            )
    if not partners and lane:
        partners = [
            n
            for n, h in people.items()
            if h["near"]
            and h["team"] == "ally"
            and distance(board["pos"], h) <= 52
            and not h["lane"]
        ]
    recent_partner = any(
        str(a.get("topic")).startswith("radar:partner:")
        and type(a.get("clock")) is int and 0 <= board["clock"] - a["clock"] < 90
        for a in heard
    )
    if lane and partners and board["clock"] <= 480 and not recent_partner:
        key = "radar:partner:" + partners[0]
        if ready(key, 480) and not any(
            a.get("topic") == "partner:" + partners[0] for a in heard
        ):
            return (
                key,
                varied(
                    lines.partner(partners[0]),
                    heard,
                ),
                480,
            )
    if board.get("persistent_upgrade") and not enemies and ready("radar:upgrade", 120):
        return (
            "radar:upgrade",
            varied(
                lines.UPGRADES,
                heard,
            ),
            120,
        )
    return None
