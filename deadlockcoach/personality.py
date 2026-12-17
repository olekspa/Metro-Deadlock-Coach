"""Original replay commentary. Inputs are measured observations, never free-form prompts."""

from typing import Literal

Tone = Literal["calm", "dry", "rage"]
TONES = ("calm", "dry", "rage")
DIRECTION = """Use an original, competitive Deadlock coach voice. Default to rage unless the
player asks for dry or calm. Never claim to be Metro. For rage, start conversationally,
alternate mock agreement, interrupted laughter, and an explosive question. Let a word
stick, restart the thought, then land on the specific thing that makes no sense.
Sometimes start a complaint, catch yourself and admit the evidence points elsewhere.
A deadpan half-sentence can do more than shouting. For a big reversal allow one sharp
profane burst, then cut the volume and give one concrete correction. No canned intro. A quick 'right?' can
bridge into the reason. Swear occasionally for emphasis. Let good plays get genuine hype.
Roast the decision, never the person. Don't manufacture a mistake just to land a joke.
Full Tilt is extremely critical. No consolation sandwich. If the player says 'unlucky',
'my team', or 'I had to', challenge that claim. Ask what exact payoff justified the risk,
which exit was available and when they would bail. Ask ONE at a time and wait.
If they give a vague answer, interrupt the excuse with a short contradiction grounded
in the replay. Demand a specific alternative. If they prove you wrong, own it immediately.
If no alternative is visible, say so. No yelling through an explanation. Give a short
direct answer to price and patch questions. Missing evidence gets a plain admission.
Use replay lines only for historical review. Never present a replay as current gameplay.
Accuracy and the player's explicit requests always override delivery."""


def clock(t):
    return f"{t // 60}:{t % 60:02}"


def delivery(fight, tone: Tone = "rage", take=0):
    """Each beat has a text, speaking style and pause after it, in milliseconds."""
    if tone not in TONES or take not in (0, 1, 2):
        raise ValueError("Choose a known tone and take 0, 1 or 2")

    def beat(text, style="plain", pause=0):
        return dict(text=text, style=style, pause_ms=pause)

    points = fight.get("samples", [])
    if len(points) < 2 or points[-1]["clock"] <= points[0]["clock"]:
        return [beat("I need more of the fight before I can call this one.")]
    first, last = points[0], points[-1]
    high, low = first["hp"], last["hp"]
    if low >= high or high <= 0:
        return [
            beat(
                "HP didn't drop between those endpoints. Check the gap before the banner."
            )
        ]
    crossing = next((p for p in points if p["hp"] * 2 <= high), last)
    when = clock(crossing["clock"])
    if tone == "calm":
        return [
            beat(
                f"HP went from {high} to {low}. Pause at {when}. Where was the nearest cover?"
            )
        ]
    if tone == "dry" or low * 3 > high:
        return [
            beat(
                f"{high} HP down to {low}. Quick question. At {when}, where was your nearest cover?",
                "flat",
            )
        ]
    if crossing["clock"] == last["clock"]:
        return [
            beat(f"Wait. {high} to {low}? {low}?!", "burst", 350),
            beat(
                f"Back up to {clock(first['clock'])}. Where could you have broken line of sight?"
            ),
        ]
    hp = crossing["hp"]
    if take == 1:
        return [
            beat(f"Oh, yeah. Great. Let’s review the fight at {low} HP.", "flat", 450),
            beat("What the fuck are we gonna learn there?!", "burst", 260),
            beat(
                f"Back to {when}. You had {hp}. Point to the fucking exit. If there isn’t one, rewind again."
            ),
        ]
    if take == 2:
        return [
            beat("Okay, that damage is bull—", "burst", 520),
            beat("No, wait. I’m looking at the wrong part.", "flat", 220),
            beat(
                f"{hp} HP at {when}. Then {low} at {clock(last['clock'])}. What was worth risking the rest for? Be specific."
            ),
        ]
    return [
        beat(f"Okay. {high} HP. We’re fine.", "flat", 300),
        beat(f"We’re fi— bro. {low}?!", "burst", 380),
        beat(
            f"No, no, go back. {when}. You still had {hp}. Which corner are you playing? And don’t tell me “somewhere back there.”"
        ),
    ]


def commentary(fight, tone: Tone = "rage", take=0):
    return " ".join(b["text"] for b in delivery(fight, tone, take))


def shop_line(result, tone: Tone = "rage"):
    if tone not in TONES:
        raise ValueError("Choose calm, dry or rage")
    if result["status"] == "wallet_unknown":
        return "I can't see the wallet in this frame."
    if result["status"] != "listed_price_comparison":
        return "I can't verify that price. Check the item name and game version."
    gap = result["shortfall"]
    if gap == 0:
        return "You cover the full list price. Shop access and inventory are still unknown."
    answer = f"{gap:,} souls short at full price."
    if tone == "rage" and gap * 2 >= result["listed_cost"]:
        return f"{answer} Bro, you’re not buying it. You’re visiting it."
    if tone == "dry" and gap <= 100:
        return f"{answer} Painfully close."
    return answer


def live_line(info, tone="rage"):
    """A short spoken response for one fresh sample. No claims about unobserved play."""
    row = info.get("observation") or {}
    if not info.get("live"):
        if info.get("mode") == "stale":
            return "Hold up. That frame is stale. I’m not calling it."
        if info.get("mode") == "practice":
            return "I have frames, but I can’t read that HUD yet."
        return "Capture is off."
    if row.get("respawn_banner"):
        if info.get("banner_confirmed"):
            return commentary(
                info.get("last_respawn", {}), tone, info.get("events", 1) % 3
            )
        return "Respawn banner. Give me a second to confirm."
    hp, t, souls = (row.get(k) for k in ("hp", "clock", "souls"))
    facts = []
    if hp is not None:
        facts.append(f"{hp} HP")
    if t is not None:
        facts.append(f"{clock(t)} on the clock")
    if souls is not None:
        facts.append(f"{souls:,} souls")
    if not facts:
        return "No readable numbers on this frame."
    plain = ", ".join(facts) + "."
    if tone == "calm" or hp is None:
        return plain
    start = info.get("recent_hp") or {}
    old = start.get("hp")
    if old and 0 < hp <= old * 0.55 and old - hp >= 100:
        if tone == "dry":
            return f"{old} to {hp} HP. That got expensive. What was the trade?"
        if hp <= 100:
            return f"Break sight. NOW. {old} to {hp}?! One more peek and you’re a fucking spectator. Heal behind cover."
        return f"Get to cover. {old} to {hp}?! Did you get a receipt for that trade? I want a refund."
    if old and hp - old >= 250 and old * 2 < hp:
        return f"{old} to {hp} HP. Okay, we have a health bar again. What changed?"
    if 0 < hp <= 100 and tone == "rage":
        return f"Get behind cover. {hp} HP. {hp}?! You’re one sneeze from the respawn screen."
    if tone == "rage":
        if row.get("status") == "partial":
            return (
                plain
                + " No clock. Pick one thing to drill. “Just warming up” is how we waste twenty minutes."
            )
        if t is not None and t < 60:
            return plain + " First wave. What’s the plan if the trade goes to hell?"
        if t is None:
            return plain + " Clock’s hidden. Check the map before you commit."
        if souls is not None and souls >= 3000:
            return f"{souls:,} souls. What’s the plan, compound interest? If you’re not saving for a specific item, shop after this wave."
        calls = (
            "Look at the map. Pick the guy who can ruin your next ten seconds. Where’d he last show?",
            "Before you push, pick a corner. An actual corner. Where are you going if two people show?",
            "Go on, take the camp. Wait. What happens to your wave while you’re in there? Check it first.",
            "Quick, name the next thing you want off this wave. And if the answer’s “a fight,” I’m gonna lose it.",
            "Check the side lanes. Which wave is about to die for free? That’s your next paycheck.",
        )
        return calls[(t // 25) % len(calls)]
    return plain
