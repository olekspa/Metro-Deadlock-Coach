"""Reviewed 2026-12-15. See docs/timings.md. Only clock-based opportunities."""

from .personality import clock, live_line

BUILD = 6913
FIRST = (
    (
        120,
        "Small camps",
        "Clear the wave first. Take the near camp if you have time.",
        "Clear the wave first. Trade a whole wave for two creeps and I’m confiscating your fucking calculator.",
    ),
    (
        180,
        "Surface boxes",
        "Sweep nearby boxes on your route.",
        "Get the boxes on the way. If you cross the whole map for a box, what the hell are we doing?",
    ),
    (
        480,
        "Sinner’s Sacrifice",
        "Push first. Check missing enemies before committing.",
        "Shove first. Count missing heroes. Punch that machine blind and guess who’s paying out the jackpot? You.",
    ),
)
BRIDGE = (
    "Bridge buffs",
    "Set up the wave and check the safer bridge.",
    "Shove if safe. Check the map. If you show up late, what the fuck are you contesting? The scenery?",
)


def opportunity(t):
    upcoming = (*FIRST, ((t + 20) // 300 * 300, *BRIDGE))
    for at, name, plain, rage in upcoming:
        if at and -20 <= t - at <= 8:
            return at, name, plain, rage


def brief(info, tone, catalog):
    fallback = live_line(info, tone)
    row = info.get("observation") or {}
    hp, t = row.get("hp"), row.get("clock")
    old = (info.get("recent_hp") or {}).get("hp")
    if (
        not info.get("live")
        or row.get("respawn_banner") is not False
        or t is None
        or hp is None
    ):
        return fallback
    if hp <= 100 or (old and hp <= old * 0.55 and old - hp >= 100):
        return fallback
    if not catalog.get("usable") or catalog.get("version") != BUILD:
        return fallback
    event = opportunity(t)
    if not event:
        return fallback
    at, name, plain, rage = event
    lead = at - t
    # One decision when several objectives share the same clock.
    if at in (1200, 2100):
        return f"Bridge buffs at {clock(at)}. Waves every {wave_interval(at)} seconds from then. Push before rotating."
    if at == 600:
        return (
            "Bridge buffs and the first Rift window. Check which side lights up before committing."
            if tone != "rage"
            else "Bridge buffs. Rift window around ten to twelve. Check the damn side lanes before committing."
        )
    if at == 300:
        if tone == "dry":
            return "Bridge buffs and medium camps at five. Shove first. Arriving late is a fine way to see an empty bridge."
        return (
            "Bridge buffs and medium camps at five. Push first. Check the safer bridge."
            if tone != "rage"
            else "Bridge buffs and medium camps at five. Shove first. Check the map. Late to bridge? Enjoy the damn scenery."
        )
    if at == 480:
        return (
            "Sinner’s Sacrifice and large camps at eight. Push first and check for missing enemies."
            if tone != "rage"
            else "Sinner’s Sacrifice and large camps at eight. Count missing heroes before you become the damn jackpot."
        )
    if tone == "rage" and lead <= 5:
        # The timer alone can't tell us if a pickup is still there.
        quick = {
            "Small camps": "Wave handled? Take the close camp. CLOSE. We’re not touring the jungle.",
            "Surface boxes": "Hit the ones on your route. Don’t drop a wave for a damn box.",
            "Bridge buffs": "Eyes on the bridge icons. Which one’s still there? Don’t walk in blind.",
            "Sinner’s Sacrifice": "Check the machine. Look at the map first. Who can walk in and take it off you?",
        }
        when = (
            f"in {lead} second" + ("s" if lead != 1 else "")
            if lead > 0
            else f"at {clock(at)}"
        )
        return f"{name} {when}. " + quick[name]
    if tone == "rage" and name == "Bridge buffs" and at > 300:
        rage = "Pick the bridge with backup. If you walk in alone, congratulations, you’re the fucking bonus objective."
    when = (
        f"in {lead} second" + ("s" if lead != 1 else "")
        if lead > 0
        else f"at {clock(at)}"
    )
    return f"{name} {when}. " + (rage if tone == "rage" else plain)


def wave_interval(t):
    return 30 if t < 1200 else 25 if t < 2100 else 20


def wave_tip(t, tone):
    interval = wave_interval(t)
    if tone == "rage":
        return f"Waves every {interval} seconds now. Check the side lanes. Who’s collecting that free money?"
    return f"Waves every {interval} seconds. Check side lanes before rotating."
