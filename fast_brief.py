"""Only trusted identifiers and fixed fields can enter model instructions."""

import json
from fast_matchup import TIPS


def instructions(memory):
    roster = {
        n: side
        for n, side in memory.get("roster", {}).items()
        if n in TIPS and side in ("self", "ally", "enemy")
    }
    hero = memory.get("controlled_hero")
    me = hero if hero in TIPS and roster.get(hero) == "self" else None
    allies = sorted(n for n, s in roster.items() if s == "ally")
    enemies = sorted(n for n, s in roster.items() if s == "enemy")
    facts = memory.get("opening_lane") or {}
    opening = {}
    if facts.get("lane") in ("blue", "yellow", "green"):
        opening["lane"] = facts["lane"]
        for key in ("partners", "opponents", "allies", "enemies"):
            team = allies if key in ("partners", "allies") else enemies
            opening[key] = sorted(n for n in facts.get(key, []) if n in team)
    packet = dict(
        controlled_hero=me, teammates=allies, enemies=enemies, opening=opening
    )
    return (
        """
Match facts from the private HUD, authoritative for identity and team membership:
"""
        + json.dumps(packet, sort_keys=True)
        + """
Never switch teams based on location or a speaker's guess. Missing names are unknown.
controlled_hero is the verified hero the student is playing this match, even without a current picture. Use only that name or 'you' to address the player. The opening lane is historical.
Partners and opponents repeatedly shared that lane. Other allies and enemies in
opening were seen there, not necessarily assigned. Never infer a lane matchup from
roster order. For current positions use only fresh evidence in this turn. Do not
announce internal detection status. Lead with a verified name and a useful play.
Do not copy these facts into fields requiring independent visual observations.
"""
    )


class MatchThread:
    def __init__(self, bridge, model, base):
        self.bridge = bridge
        self.model = model
        self.base = base
        self.thread = None
        self.key = None

    def get(self, memory):
        suffix = instructions(memory) if memory is not None else ""
        key = ((memory or {}).get("match_epoch"), suffix)
        if self.key != key:
            new = self.bridge.rpc(
                "thread/start",
                model=self.model,
                ephemeral=True,
                approvalPolicy="never",
                sandbox="read-only",
                useSearchMcp=False,
                baseInstructions=self.base + suffix,
            )["thread"]["id"]
            if self.thread:
                self.bridge.send("thread/unsubscribe", {"threadId": self.thread})
            self.thread = new
            self.key = key
        return self.thread
