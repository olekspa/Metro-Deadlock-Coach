"""Lane-specific defense from corroborated game-window observations."""

LANES = ("yellow", "blue", "green")
TARGETS = ("Walker", "Guardian")
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["lane", "target", "earlier", "latest", "player"],
    "properties": {
        "lane": {"type": "string", "enum": ["unknown", *LANES]},
        "target": {"type": "string", "enum": ["unknown", *TARGETS]},
        "earlier": {"type": "boolean"},
        "latest": {"type": "string", "enum": ["unknown", "siege", "damage"]},
        "player": {"type": "string", "enum": ["away", "defending", "unknown"]},
    }
}
PROMPT = """First, even on skip, inspect each enlarged minimap for pressure on OUR
structures. Trace the colored rail to the allied base. Identify the most urgent
friendly Walker or Guardian and its lane by rail color. Never use a hero's color.
Set earlier true only if an enemy wave or enemy hero is visibly pressing this same
structure in a prior view. Latest siege requires enemy units visibly at that same
friendly structure in the last view. Damage requires a direct attack marker or
visible structure HP loss too. A distant wave, missing ally, nearby icon, empty
lane or destroyed structure is insufficient. Use unknown for ambiguous side,
lane, structure or pressure. Player away requires a clear self marker elsewhere,
defending requires visible defense at that structure. Never assume a safe route."""


def defense(result, frames):
    d = result.get("defense")
    if not isinstance(d, dict) or len(frames) < 2 or not all(f.get("map_panel") for f in frames):
        return None
    last = frames[-1]
    if any(type(result.get(k)) is not int or result[k] != last.get(k) for k in ("hp", "clock")):
        return None
    if (d.get("earlier") is not True or d.get("latest") not in ("damage", "siege")
            or d.get("lane") not in LANES or d.get("target") not in TARGETS
            or d.get("player") not in ("away", "defending", "unknown")):
        return None
    return d


def lines(lane, target, player):
    start = f"{lane.title()} lane! Our {target}'s under pressure."
    if player == "away":
        return (f"{start} Rotate if you can, bro.",
                f"{lane.title()} {target}, hello? Get over there if it's safe.",
                f"{lane.title()} lane, bro. Can you save that {target} or what?",
                f"Our {lane} {target} needs help. Check the zip, please.",
                f"{lane.title()} {target}. Like, are we charging admission? Rotate if safe.",
                f"{start} Can you get back or are we sightseeing?")
    if player == "defending":
        return (f"{lane.title()} {target}. Clear the wave first, bro.",
                f"{lane.title()} lane. Save the {target}. Fuck the chase.",
                f"{lane.title()} {target}. Kill the creeps. The hero can wait.",
                "Blue Guardian. Play that corner, bro." if (lane, target) == ("blue", "Guardian")
                else f"Keep the {lane} {target} alive. Play the corner, genius.",
                f"{lane.title()} lane. Make them dive the {target}, don't walk out.",
                f"{lane.title()} {target}. Thin the wave from cover, please.")
    return (f"{start} Who can cover it?",
            f"Check {lane} lane. Our {target} needs help, bro.",
            f"Our {lane} {target}, by the way. Can anybody catch that wave?",
            f"Hello? {lane.title()} {target}. Check the map before you commit.",
            f"{lane.title()} lane. We're getting a very expensive lesson in {target} defense.",
            f"{lane.title()} {target}, by the way. Can we get someone there?")


def wave_lines(lane, kind):
    side = lane.title()
    return {
        "incoming": (
            f"{side} wave coming in. Who's collecting that free money?",
            f"Look at {lane}, bro. Catch that wave before you wander off.",
            "Green wave, bro. Catch it from cover." if lane == "green"
            else f"{side} lane's pushing in. Farm it from cover, please.",
            f"Incoming wave on {lane}. Can we get paid for once?",
            f"{side} creeps are coming to you. Let them do the walking.",
        ),
        "push": (
            f"{side} wave's at their structure. Hit it if it's safe.",
            f"Look at {lane}. Use those creeps before they evaporate.",
            f"{side} lane. Free escort service. Walk in with your wave.",
            f"Our {lane} wave made it. Get structure damage if you can.",
            f"{side} lane, hello? Make them answer that push.",
        ),
        "numbers": (
            f"Two showed on {lane}. Count heads before you go in.",
            f"{side} lane's getting crowded. Check your exit, bro.",
            f"Multiple enemies on {lane}. Please don't audition for a highlight reel.",
            f"Look at {lane}. Bring a friend or give them space.",
            f"{side} lane. Like, how many of them did you count?",
        ),
    }[kind]
