"""Sparse Walker observations. A hidden objective is never evidence of a kill."""

from fast_defense import LANES

KEYS = [side + "_" + lane for side in ("our", "enemy") for lane in LANES]
SIGNALS = ("standing", "attacked", "low", "destroyed")
SCHEMA = {
    "type": "array",
    "items": {
        "type": "string",
        "enum": [key + ":" + signal for key in KEYS for signal in SIGNALS],
    },
}
GUARDIAN_PROMPT = """
For guardians apply the same rules to the outer first-tier Guardian per lane,
never a Base Guardian or Walker. Use guardians=[] when uncertain. In both
fields destroyed must be independently visible in this view. Never repeat
a previous read as new evidence."""
PROMPT = """
For walkers, inspect the final image independently of dialogue and previous calls.
Return only clearly identified Walker observations (our or enemy, rail color).
Trace the rail to its base and distinguish the Walker from a Guardian. Standing
requires an unmistakable intact Walker marker or model. Attacked requires visible
hits or an attack indicator. Low requires a visible near-empty Walker HP bar.
Destroyed requires an explicit destruction message, destroyed-state marker or
visible collapse attributable to that side and lane. Never infer from missing,
overlapping or obscured icons, silhouettes, nearby players or wave position.
Omit ambiguous reads. Return [] if none. Never copy historical Walker records.
"""
RULES = """
walker_status and guardian_status keys are side_lane. Our structures defend
our base, enemy structures defend theirs. A wave means nearby opposing creeps,
not proof of hits. Never assume an enemy player or a clear path from a wave.
For shrine questions: shrines are defensive base structures. Protect ours or
attack theirs. There is NO shrine activation, interaction, capture or channel.
A Friendly Shrine label is not an instruction to interact.
Missing structures have unknown status. Use only fresh positive
evidence or confirmed destroyed records. A player's claim, old coach line, missing
icon or pressure alone cannot verify destruction. Never estimate exact HP.
"""


def read(result, frames, field="walkers"):
    if not frames or not frames[-1].get("map_panel"):
        return {}
    if any(
        type(result.get(k)) is not int
        or result[k] < 0
        or result[k] != frames[-1].get(k)
        for k in ("clock", "hp")
    ):
        return {}
    values = result.get(field)
    if not isinstance(values, list):
        return {}
    out = {}
    for item in values:
        if not isinstance(item, str) or item not in SCHEMA["items"]["enum"]:
            continue
        key, value = item.split(":")
        if key in out and out[key] != value:
            out[key] = None
        else:
            out[key] = value
    return {k: v for k, v in out.items() if v}


def update(data, frame, result, kind="walker"):
    t = frame["clock"]
    signals = dict(result.get(kind + "_reads") or {})
    d = result.get("defense") or {}
    if d.get("target") == kind.title() and d.get("lane") in LANES:
        key = "our_" + d["lane"]
        if signals.get(key) == "destroyed":
            signals.pop(key)
        elif signals.get(key) != "low":
            signals[key] = "attacked" if d["latest"] == "damage" else "siege"
    if not signals:
        return
    records = data.setdefault(kind + "s", {})
    for key, signal in signals.items():
        if key not in KEYS or signal not in (*SIGNALS, "siege"):
            continue
        local = data.get("local_structures", {}).get(kind + "_" + key)
        if (
            signal == "destroyed"
            and local
            and local["clock"] >= t
            and local["gap"] == frame["gap"]
        ):
            continue
        old = records.get(key, {})
        if old.get("clock", -1) >= t:
            continue
        # Destruction is match-long. Require a second independent recognition.
        repeated = (
            old.get("status") == "destroyed"
            and old.get("gap") == frame["gap"]
            and (old.get("confirmed") or 2 <= t - old["clock"] <= 30)
        )
        if (
            signal == "destroyed"
            and old.get("status") == signal
            and t - old["clock"] < 2
        ):
            continue
        conflict = (
            old.get("status") == "destroyed"
            and old.get("confirmed")
            and signal != "destroyed"
        )
        records[key] = {
            "clock": t,
            "status": signal,
            "life": frame["life"],
            "gap": frame["gap"],
            "confirmed": bool(repeated if signal == "destroyed" else not conflict),
        }
        print(
            kind + " read",
            key,
            signal,
            t,
            "confirmed" if records[key]["confirmed"] else "pending",
            flush=True,
        )


def snapshot(data, state, t, kind="walker"):
    result = {}
    for key, row in data.get(kind + "s", {}).items():
        age = t - row["clock"]
        if age < 0 or not row["confirmed"]:
            continue
        if row["status"] != "destroyed" and (
            age > 15 or row["life"] != state["events"] or row["gap"] != state["gaps"]
        ):
            continue
        result[key] = {"status": row["status"], "clock": row["clock"]}
    for key in KEYS:
        row = data.get("local_structures", {}).get(kind + "_" + key)
        if not row or row["gap"] != state["gaps"] or row["life"] != state["events"]:
            continue
        age = t - row["clock"]
        if not 0 <= age <= 5:
            continue
        previous = result.get(key)
        if previous and previous["status"] == "destroyed":
            if row["clock"] >= previous["clock"]:
                result.pop(key)
            continue
        if previous and (
            previous["clock"] > row["clock"]
            or (
                previous["status"] != "standing"
                and row["status"] == "standing"
                and row["clock"] - previous["clock"] <= 5
            )
        ):
            continue
        result[key] = {"clock": row["clock"], "status": row["status"]}
    return result


def local_update(data, frame, measurements):
    """Two separate reads per site, keyed by the allied rail colors."""
    t = frame["clock"]
    old = data.get("structure_frame", {})
    if t <= old.get("clock", -1):
        return
    data["structure_frame"] = {k: frame[k] for k in ("clock", "life", "gap")}
    data["structure_frame"]["read"] = measurements
    if (
        t - old.get("clock", -100) > 5
        or frame["life"] != old.get("life")
        or frame["gap"] != old.get("gap")
    ):
        return
    last = old["read"]
    left, right = "our_walker_0", "our_walker_2"
    if all(
        k in measurements and k in last and measurements[k]["color"] == last[k]["color"]
        for k in (left, right)
    ):
        colors = [measurements[k]["color"] for k in (left, right)]
        if set(colors) == {"green", "yellow"}:
            data["structure_rails"] = [colors[0], "blue", colors[1]]
    rails = data.get("structure_rails", [None, "blue", None])
    if any(
        k in measurements and rails[i] and measurements[k]["color"] != rails[i]
        for k, i in ((left, 0), (right, 2))
    ):
        data.pop("structure_rails", None)
        data.pop("local_structures", None)
        return
    records = data.setdefault("local_structures", {})
    for site, obs in measurements.items():
        if site not in last or obs["color"] != last[site]["color"]:
            continue
        side, kind, col = site.split("_")
        lane = rails[int(col)]
        if not lane or (side == "our" and obs["color"] != lane):
            continue
        signal = obs["signal"]
        if signal == "wave" and last[site]["signal"] != "wave":
            signal = "standing"
        key = kind + "_" + side + "_" + lane
        prior = records.get(key, {})
        if (
            signal == "standing"
            and prior.get("status") in ("attacked", "wave")
            and t - prior["clock"] <= 3
        ):
            continue
        if prior.get("status") != signal:
            print("Local structure", key, signal, t, flush=True)
        records[key] = {
            "clock": t,
            "life": frame["life"],
            "gap": frame["gap"],
            "status": signal,
        }
        # A later confirmed local diamond contradicts a claimed destruction.
        # Retire the claim permanently instead of reviving it when the crop expires.
        remote = data.get(kind + "s", {})
        k = side + "_" + lane
        prior_read = remote.get(k, {})
        if prior_read.get("status") == "destroyed" and prior_read["clock"] <= t:
            remote.pop(k)
