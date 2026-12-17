"""One live, evidence-bound Luna briefing, with updates as the lane resolves."""
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from fast_matchup import TIPS, taught


def facts(ctx):
    roster = ctx.get("roster", {})
    if ctx.get("as_of", 0) > 120:
        # Mark late joins so plan() and valid() suppress stale opening lines.
        hero = ctx.get("controlled_hero")
        return dict(epoch=ctx.get("match_epoch"), hero=hero if hero in TIPS else None,
                    lane=None, partners=[], enemies=[], seen=[], late=True)
    opening = ctx.get("opening_lane") or {}
    lane_read = ctx.get("lane_context") or {}
    lane = lane_read.get("lane") or opening.get("lane")
    if lane and opening.get("lane") != lane:
        opening = {}
    hero = ctx.get("controlled_hero")
    partners = lane_read.get("partners") or opening.get("partners", [])
    opponents = [x["hero"] for x in ctx.get("recent_lane_opponents", [])
                 if 0 <= ctx["as_of"] - x["seen_at"] <= 30]
    opponents.extend(opening.get("opponents", []))
    # Repeated radar contact is weaker than a confirmed lane assignment.
    seen = [x["hero"] for x in ctx.get("local_sightings", [])
            if lane and x.get("lane") == lane and x.get("team") == "enemy"
            and x.get("same_lane_at_sighting") and 0 <= x["age_s"] <= 12
            and x["hero"] not in opponents]
    seen.extend(n for n in opening.get("enemies", []) if n not in opponents)

    def team(names, side):
        return [n for n in dict.fromkeys(names)
                if n != hero and n in TIPS and roster.get(n) == side][:2]
    return dict(epoch=ctx.get("match_epoch"), hero=hero if hero in TIPS else None,
                lane=lane if lane in ("green", "blue", "yellow") else None,
                partners=team(partners, "ally"), enemies=team(opponents, "enemy"),
                seen=team(seen, "enemy") if not opponents else [])


def plan(ctx, history):
    data = facts(ctx)
    if not data["epoch"]:
        return
    old = [json.loads(a["topic"][6:]) for a in history
           if str(a.get("topic")).startswith("brief:{")]
    if data.get("late"):
        return
    data["first"] = not old
    data["enemies"] = [n for n in data["enemies"] if not any(n in x["enemies"] for x in old) and not any(a.get("topic") in ("radar:enemy:"+n, "matchup:"+n, "lane-threat:"+n) for a in history)]
    data["seen"] = [n for n in data["seen"] if not taught(history, n)]
    if old and not (data["enemies"] or data["seen"] or
                    (data["hero"] and not any(x["hero"] for x in old)) or
                    (data["partners"] and not any(x["partners"] for x in old))):
        return
    return data


def valid(data, ctx):
    current = facts(ctx)
    return (data.get("late") == current.get("late") and data["epoch"] == current["epoch"] and data["hero"] == current["hero"]
            and (not data["lane"] or data["lane"] == current["lane"])
            and all(set(data[k]) <= set(current[k]) for k in ("partners", "enemies", "seen")))


def accepts(line, data):
    if not line or len(line) > 330 or "\n" in line or "|" in line:
        return False
    def mentions(n):
        return re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", line, re.I)
    names = set(data["partners"] + data["enemies"] + data["seen"])
    if data["hero"]:
        names.add(data["hero"])
    if re.search(r"(?i)\b(?:coach\s*metro|bots?)\b", line):
        return False
    if data["lane"] and not mentions(data["lane"]):
        return False
    if any(mentions(c) for c in ("green","blue","yellow") if c != data["lane"]):
        return False
    return all(mentions(n) for n in names) and not any(mentions(n) for n in TIPS.keys()-names)


# Short delivery cues, not a bank of completed introductions.
# First two checked by ear in research/metro/voice-quotes.md (2:16, 1:00).
# Next three from the caption index research/metro/quotes.md (R 3:09,
# R 2:14, L 3:01). Last three are original variations.
JABS = (
    "You're brain dead.", "You're fucking terrible.",
    "Use your brain, please, idiot.", "Are you stupid?", "You're brain dead, bro.",
    "Don't be a brain-dead idiot.", "Think for half a second, genius.",
    "You've got a brain, bro. Use it.",
)


def roast_direction(tone, targets, folder):
    if tone != "rage" or not targets:
        return ""
    from fast_tactics import rotating_line
    cue = rotating_line(JABS, folder)
    rhythm = rotating_line((
        "Open with the student hero and matchup.",
        "Start with the warning, then finish with the partner and wave plan.",
        "Lead with the lane and partner. Give the jab as a quick aside before explaining the counter.",
        "Speak like a dry question and answer.",
    ), folder)
    return f"""{rhythm}
Full Tilt: roast the student directly, in second person, once. Keep a normal,
almost polite volume. Make the jab a short complete sentence, never a dangling conditional.
Avoid 'ignore me', 'or you're', and 'if you do'.
Use this short fragment or a close variation: {cue}
No insults aimed at teammates. Always include the counterplay. Never claim a mistake already happened."""


def generate(model, data):
    from contextlib import closing
    from deadlockcoach.voice import Bridge
    from fast_matchup import load_tips
    from fast_brief import MatchThread
    import time
    tips = load_tips()
    targets = data["enemies"] + data["seen"]
    if any(n not in tips for n in targets):
        return ""
    task = {k:v for k,v in data.items() if k != "epoch"}
    from codex_coach import selected_tone
    task["tone"] = selected_tone()
    if data["hero"] and data["enemies"]:
        from fast_codex import reference
        from fast_stats import select
        roster = {n:"enemy" for n in data["enemies"]}
        roster.update({n:"ally" for n in data["partners"]})
        stats = select(reference.current(), dict(controlled_hero=data["hero"],
                       roster=roster, opening_lane=dict(partners=data["partners"], opponents=data["enemies"])))
        if stats:
            task["historical PvP only, never quote numbers or predict a win"] = stats
    task["counterplay"] = {n: tips[n]["tip"] for n in targets}
    instructions = """Write a fresh spoken Deadlock opening for a private practice match.
Return only natural English dialogue, max 38 words. Aim for 18 if no enemies. You are a coach already speaking to the player.
Never greet, introduce yourself or say your name. Use hero names or enemies. Never mention match type.
Address the player by their exact hero if known. Say the exact lane color if known.
Make teams clear in natural speech. Use exact names. Say who is with the player and who they are
laning against. Heroes in seen only showed on this lane earlier. Name them as past sightings,
never assigned opponents. Never use stiff labels like friendly or opposition.
Give one concrete lane plan combining the supplied counters for EACH enemy with wave positioning.
Paraphrase the counters. Sound like a coach sitting beside the player, speaking at normal volume.
In rage tone even without confirmed enemies, add one dry jab about the tempting bad play, never a claim it happened. No polite pep talk. In rage tone with opponents, say who they're laning against, then give the warning as a direct command.
Use everyday contractions. No announcer shorthand like 'hook danger' or 'deny the angle'.
For Bebop explicitly warn about the hook. Pick ONE concrete way to use cover against it in your own words.
Keep the jab short and conversational. Never recite a list of insults.
No unrelated punchline or invented past failure. Dry tone stays wry, calm tone stays straightforward.
No fabricated details, no
cooldown or unlock claims, no current positions. Omit missing facts silently. Never guess names.
If only hero or lane is known give one useful opening move. With neither, keep it to a quick
first-wave habit without a greeting. No stage directions, labels, quotes, or emojis."""
    if data.get("late"):
        instructions += " Late join overrides opening guidance. Give only a short check-in. No first wave, lane or positioning advice."
    instructions += "\n" + roast_direction(task["tone"], targets, "private/fast")
    with closing(Bridge()) as b:
        b.rpc("initialize", clientInfo={"name":"fast_coach","version":"1.0"},
              capabilities={"experimentalApi":True})
        b.send("initialized", {}, True)
        thread = MatchThread(b, model, instructions).get(None)
        turn = b.rpc("turn/start", threadId=thread, effort="none",
                     input=[dict(type="text", text=json.dumps(task), text_elements=[])])["turn"]["id"]
        end = time.monotonic() + 10
        line = ""
        while time.monotonic() < end:
            event = b.get(end)
            p = event.get("params", {})
            if p.get("threadId") != thread:
                continue
            if event.get("method") == "item/completed" and p.get("turnId") == turn and p["item"]["type"] == "agentMessage":
                line = p["item"]["text"].strip()
            if event.get("method") == "turn/completed" and p["turn"]["id"] == turn:
                return line if p["turn"]["status"] == "completed" and accepts(line, data) else ""
    return ""


def request(model, data):
    try:
        result = subprocess.run([".venv/Scripts/python.exe", __file__, model],
                                input=json.dumps(data), text=True, stdout=subprocess.PIPE,
                                timeout=18, check=True)
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print("Opening generation failed", type(exc).__name__, flush=True)
        return ""


class Director:
    def __init__(self, model):
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.model = model
        self.reset()

    def reset(self):
        self.job = self.start = None
        self.next_check = self.retry = 0
        self.attempts = {}
        self.sent = None
        self.finished = False

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

    def poll(self, watch, state, now, event):
        clock = state["observation"]["clock"]
        if event == "analysis" and str(watch.issue).startswith(
                ("opening:", "matchup:", "partner:", "rail:", "lane-threat:")):
            event = None
        if self.finished or type(clock) is not int or (state["observation"].get("hp") or 0) <= 100:
            return event
        if event or now < self.next_check:
            return event
        self.next_check = now + (.5 if self.job or clock < 120 else 2)
        if self.start is None:
            self.start = now
        ctx = watch.memory.context(state)
        history = watch.memory.playback()
        data = plan(ctx, history)
        if clock > 120:
            self.finished = True
            return
        if self.job and self.job.done():
            line = self.job.result()
            self.job = None
            if line and data == self.sent and self.life == (state["events"], state["gaps"]):
                watch.issue = "brief:" + json.dumps(data, separators=(",", ":"))
                watch.line = line
                watch.stamp = watch.last = now
                self.retry = now + 15
                return "analysis"
        if not data or self.job or (data == self.sent and now < self.retry):
            return
        if now-self.start < (2 if data["hero"] else 6) and not data["enemies"] and not data["seen"]:
            return
        key = json.dumps(data)
        if self.attempts.get(key, 0) >= 3:
            return
        self.attempts[key] = self.attempts.get(key, 0) + 1
        self.life = state["events"], state["gaps"]
        self.sent = data
        self.job = self.pool.submit(request, self.model, data)
        self.retry = now + 4


if __name__ == "__main__":
    print(json.dumps(generate(sys.argv[1], json.load(sys.stdin))))
