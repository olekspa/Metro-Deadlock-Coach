"""Turn validated observations into bounded tactical context. No camera or network."""

import json
import re

from .match import swing

# These questions occurred during play. Recognize the intent even with a partial
# transcript and without a question mark. Do not send raw ASR to the reviewer.
SCREEN = re.compile(
    r"\b(?:snap ?shots?|screen ?shots?|pictures?|what (?:are we doing|about now|happened(?: there)?|do (?:we|i) do)|what(?:'s| is) (?:going on|happening)|fight or (?:or )?(?:run|back)|push or (?:not|back)|should (?:we|i) (?:push|fight|retreat)|(?:you(?:'re| are) )?not coaching me|coach me(?: now)?|(?:did you|you) see (?:it|that))\b",
    re.I,
)
URGENT = re.compile(
    r"\b(?:fight or (?:or )?(?:run|back)|run or fight|push or (?:not|back)|quick quick)\b",
    re.I,
)
REVIEW = re.compile(
    r"\b(?:what happened|what just happened|my death|who died|i went down|i died|when i died|last death|i just died|i just (?:got a kill|killed)|my kill|you didn't (?:get|react)|you missed)\b",
    re.I,
)


def situation(info):
    """A confirmed respawn banner belongs to this player. Portraits are separate."""
    r = info.get("observation") or {}
    if not info.get("live"):
        return {}
    facts = {}
    if info.get("banner_confirmed") and r.get("respawn_banner") is True:
        facts["player"] = "dead, own respawn banner confirmed"
    elif r.get("respawn_banner") is False and r.get("hp"):
        facts["player"] = "alive"
    if all(type(r.get(k)) is int for k in ("allies_down", "enemies_down")):
        facts["allied_timers"] = r["allies_down"]
        facts["enemy_timers"] = r["enemies_down"]
    return facts


def urgent_readback(info, question):
    """Team timers justify a regroup. They cannot establish who is nearby."""
    facts = situation(info)
    if (
        URGENT.search(question or "")
        and facts.get("player") == "alive"
        and "allied_timers" in facts
        and swing(info["observation"]) == "outnumbered"
    ):
        return "Back off! Several teammates are down. Wait for the regroup."


def scene_lesson(view):
    """A reviewer may skip a predefined event and still supply useful evidence."""
    if not view:
        return None
    details = set(view.get("details", ()))
    signals = set(view.get("signals", ()))
    if "multiple_opponents_visible" in signals and (
        "nearby_cover_visible" in signals or "in_open_ground" in details
    ):
        return "crossfire_risk"
    if "hostile_wave_visible" in signals and (
        "friendly_walker_visible" in details or "friendly_guardian_visible" in details
    ):
        return "wave_near_structure"
    if "in_open_ground" in details and any(
        d.startswith("enemy_")
        and d
        in {"enemy_left", "enemy_right", "enemy_ahead", "enemy_above", "enemy_below"}
        for d in details
    ):
        return "exposed"
    if "in_shop" in details and "inside_base" in details and view.get("hero"):
        return "leaving_base"
    if (
        "on_zipline" in details
        and view.get("hero")
        and any(x.startswith("lane_") for x in details)
    ):
        return "lane_entry"


LESSONS = {
    "crossfire_risk": "Multiple opponents were visible. Explain how to avoid giving them two angles. No invented gank.",
    "wave_near_structure": "Hostile wave and allied structure visible. Suggest checking wave pressure. Do not claim damage.",
    "exposed": "Opponent and open ground visible. Explain how to limit exposure.",
    "leaving_base": "Mention the observed hero by name and the shop, then give one specific lane or regroup check before leaving. Never invent prior mistakes.",
    "lane_entry": "Say the observed hero and lane color. Give a practical check before landing. No invented matchups.",
    "advantage": "Enemy respawn timers create a short window. Convert it with an available wave, avoid a chase.",
    "outnumbered": "Allied respawn timers. Choose a defensive regroup instead of another isolated fight.",
    "lost": "Your team's portraits were all on timers. Plan the next regroup.",
    "won": "All opponents showed respawn timers. Choose an objective if a wave is available.",
    "own_death": "The student died. Say YOU died, then explain what the evidence cannot establish about the cause. One reset decision. No teammate attribution.",
    "death": "The STUDENT just died. One playful jab about the reset plus a useful next-life check. Do not invent the cause or blame a teammate.",
}


def tactical_packet(
    info, tone, topic, *, scene=None, age=None, answer=False, history=()
):
    facts = situation(info)
    if scene:
        facts["snapshot"] = scene
        facts["snapshot_age_s"] = age
    if history:
        facts["recent_events"] = list(history)[-3:]
    style = {
        "rage": "Full Tilt. Short, playful, profane if it fits.",
        "dry": "Deadpan.",
        "calm": "Calm.",
    }[tone]
    task = (
        "Answer the student's last question once."
        if answer
        else "Make one proactive call now."
    )
    return (
        "DECISION. "
        + task
        + " "
        + LESSONS.get(
            topic,
            "Use the latest verified facts. Give a practical decision even if the camera is unavailable.",
        )
        + " Lead with one move and its visible reason. 18 words max. A snapshot is historical. Timers never prove isolation or local numbers. No invented safety, kills, causes, HP or wallet. No status narration. "
        + style
        + " "
        + json.dumps(facts, separators=(",", ":"))
    )


def live_opportunity(info, ctx, scenes, now):
    r = info.get("observation") or {}
    if not info.get("live") or r.get("clock") is None:
        return None
    if info.get("banner_confirmed") and r.get("respawn_banner"):
        return "death"
    if r.get("respawn_banner") is not False or (r.get("hp") or 0) <= 100:
        return None
    if all(type(r.get(k)) is int for k in ("allies_down", "enemies_down")):
        key = swing(r)
        if key in LESSONS:
            return key
    if (
        ctx.last_scene
        and ctx.scene_stamp is not None
        and ctx.scene_generation == scenes.generation
        and 0 <= now - ctx.scene_stamp <= 12
        and 0 <= r["clock"] - ctx.last_scene["at"] <= 12
        and ctx.scene_pending
        and not ctx.last_scene.get("evidence")
    ):
        return scene_lesson(ctx.last_scene)
