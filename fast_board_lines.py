"""Original callouts informed by research/metro/voice-quotes.md and quick-reference.md."""

from fast_matchup import TIPS


def rotate(name, choices, count):
    # Distribute the delivery patterns across the roster without salted hashes.
    start = list(TIPS).index(name) if name in TIPS else 0
    # Keep the old cached subset first, but expose every script even if
    # the stride and pool size share a divisor.
    first = [choices[(start + i * 3) % len(choices)] for i in range(count)]
    return tuple(dict.fromkeys([*first, *choices]))


def threat(name, tip):
    if not tip:
        return (f"{name} nearby. Check the next corner before you walk up.",)
    if name not in tip:
        tip = f"{name} nearby. {tip}"
    return rotate(
        name,
        (
            f"{name} nearby. {tip}" if not tip.startswith(name + " nearby.") else tip,
            f"Okay, okay. {tip}",
            f"Use your brain, please. {tip}",
            f"Look, {name} showed. {tip}"
            if not tip.startswith(name + " nearby.")
            else "Look, " + tip,
            f"Quick reminder, bro. {tip}",
            f"Like, actually listen. {tip}",
            f"{tip} Please.",
            f"{tip} You're welcome, by the way.",
        ),
        3,
    )


def partner(name):
    return rotate(
        name,
        (
            f"{name} is nearby. Check their angle before you peek.",
            f"Okay, {name} is close. Make it a two on one.",
            f"{name} showed nearby. Can you actually go together?",
            f"Look at {name}. Give them an angle. They can't shoot through your ego.",
            f"You see {name}? Wait for the same peek, please.",
            f"{name} is right there. Trade together, bro.",
            f"Wait for {name}. Since when is feeding one at a time the fucking meta?",
            f"{name} is close. Push together. It's not fucking rocket science.",
            f"{name} is here. Two people, one brain. Share it. Peek together.",
            f"Wait for {name}. Two separate one-v-ones? Fucking genius.",
            f"{name} is close. Give them a trade, not a front row seat.",
            f"Look at {name}. Go on the same beat. Use your brain, please.",
        ),
        2,
    )


def deep(name, color):
    return rotate(
        name,
        (
            f"{name} showed on {color}. Check the wave before you go sightseeing, genius.",
            f"Look {color}. {name} showed there. Who can cover that lane?",
            f"{name} on our side of {color}. Check the next push, bro.",
            f"{name} on {color}. Hello? Who the fuck is clearing that wave?",
            f"Okay, {name} showed {color}. Who's catching that?",
            f"{color.title()} lane, by the way. Check how far {name} got.",
            f"{name} showed {color}. Can someone actually cover?",
            f"Check {color} before you leave. {name} showed up.",
            f"{name} on {color}. Who the fuck is catching that push?",
            f"Look {color}. {name} got that far? Check the zip back.",
            f"{color.title()}, bro. {name} is over here playing real estate agent. Check the push.",
            f"{name} showed {color}. Count who's missing before you run in like a dumbass.",
        ),
        3,
    )


def base(name):
    return rotate(
        name,
        (
            f"{name} showed near our base. Check the push before you chase.",
            f"Our base, bro. {name} is down there. Who's going back?",
            f"Hello? {name} near base. Check the wave, please.",
            f"{name} showed at our end. Look at base before you do anything stupid.",
            f"Check base. {name} got close. Like, really close.",
            f"Okay, {name} near our base. Can you get back in time?",
            f"Base, base. {name} showed there. Count who's home.",
            f"{name} showed near home. Check the defense, genius.",
        ),
        2,
    )


def pressure(color):
    return (
        f"{color.title()} lane just flashed. Check who can catch that wave.",
        f"Pressure on {color}. Cover it if you can. Don't lose two lanes, Einstein.",
        f"Check {color} before you take that next fight.",
        f"{color.title()} needs a look. Is the fucking wave supposed to clear itself?",
        f"Look {color}. Who's covering? Genuine question. Who?",
        f"Check {color} before you chase. Don't trade a building for a fucking jog.",
        f"{color.title()} pressure. Count heads before you volunteer for spectator mode.",
        f"{color.title()} needs a look. Who can clear without getting jumped?",
        f"Look at {color}, bro. Who's going back for that?",
        f"Hello? {color.title()} lane. Who's actually defending?",
        f"Okay, okay. Check {color}. Can you get there safely?",
        f"{color.title()} just flashed. Look at the damn map, please.",
    )


UPGRADES = (
    "Point available. What are we leveling next, genius?",
    "Check the upgrade. If you're banking points, tell me what for.",
    "Ability point, bro. Has the build got a plan or are we winging this shit?",
    "Got a point. Look at the next rank when you're safe.",
    "Upgrade's there. Decide before somebody jumps your ass.",
    "What's the next breakpoint? Check your ability points.",
    "Point up. If you're saving for a big rank, fine. Otherwise spend it.",
    "Ability upgrade. Don't open that shit in the middle of a fight.",
    "Okay, what are we maxing? You've got a point sitting there.",
    "Check your skills behind cover. Free power, bro.",
    "Upgrade available. Is this in the build or did you just forget?",
    "Point ready. Read the next rank before you mash something stupid.",
    "Ability upgrade, bro. Pick it before the next fight.",
    "That green prompt? Spend your point when you get cover.",
    "Upgrade available. Saving it for the sequel?",
    "Check your ability points. Take the upgrade before you peek.",
    "Okay, free upgrade. What are we waiting for, a written invitation?",
    "Spend that ability point when it's safe. It pays zero fucking interest.",
    "Ability point. Please tell me you're saving that on purpose.",
    "Green prompt, bro. Take a second behind cover and upgrade.",
)


def approved_takes(root):
    import json

    try:
        return json.loads((root / "lab/cuda06/approved.json").read_text())["qwen"]["2"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
