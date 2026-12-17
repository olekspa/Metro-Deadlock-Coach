"""Short, evidence-gated callouts. Rage delivery stays separate from urgency."""

import json
import os
import time
import subprocess
from concurrent.futures import ThreadPoolExecutor

from deadlockcoach.tactics import opportunity, wave_interval
from fast_scene import eligible, fresh

# Casual restarts, false agreement and afterthoughts from research/metro.
LINES = {
    "Small camps": (
        2,
        "Small camps soon. Clear your lane before you disappear, genius.",
    ),
    "Surface boxes": (
        2,
        "Boxes soon. On the way, bro. Trading a wave for a box is fucking garbage.",
    ),
    "Bridge buffs": (
        2,
        "Shove for bridge, bro. Go alone and you're the fucking buff.",
    ),
    "Sinner’s Sacrifice": (
        3,
        "Sinner's at eight. Shove first, then check who's missing.",
    ),
    "opening": (
        2,
        "Okay, listen. Secure the wave before you start your little boxing career.",
    ),
    "creeps": (2, "Check the next wave, bro. Free souls. Actually free."),
    "rotate": (2, "Before you rotate, who catches your wave? Hello?"),
    "lane": (2, "Okay, okay. One more camp? Check your creeps first, by the way."),
    "gank": (5, "Two angles! Get behind cover, bro. Stop, stop!"),
    "guardian": (
        4,
        "Pressure their Guardian with the wave. Don't chase, for fuck's sake.",
    ),
    "guardian_defense": (4, "Our Guardian! Clear the wave from cover. Hello?"),
    "walker_defense": (4, "Defend the Walker together. Clear creeps first, bro."),
    "push_walker": (4, "Hit the Walker with your wave. Fuck the sightseeing tour."),
    "push_base": (4, "Hit their base together. Kills can wait, by the way."),
    "base_defense": (5, "Get back to base! Clear the damn wave together."),
    "wave": (2, "Incoming creeps. Secure the souls from cover, please."),
    "points": (2, "Ability points, by the way. Saving them for next game?"),
    "wallet": (2, "Check your shop timing, bro. Souls don't spend themselves."),
    "rift": (2, "Check the Rift. Solo contest? That's a fucking donation."),
    "mid_fight": (4, "Fight at mid. Count teammates before you commit, bro."),
    "mid_ready": (2, "Midboss is up. Set lanes first. Use your brain, please."),
    "mid_soon": (2, "Midboss soon. Push lanes and check entrances, bro."),
    "close_pressure": (4, "Close pressure. Make space. Hello?"),
    "group": (2, "Okay, you're grouped. What's the objective?"),
    "fight": (3, "Check your exit before committing, bro. Where's your cover?"),
}
LINES["Sinner's Sacrifice"] = LINES["Sinner’s Sacrifice"]


VARIANTS = {
    "Small camps": (
        "Bro, count the creeps dying in lane before you go shopping for one camp.",
        "Smalls soon. Shove first. Your partner didn't queue for a solo lane.",
        "You got a gap after the wave? Great. One camp, then get your ass back.",
        "Smalls in a second. If the wave's at your tower, guess which one pays better.",
        "Small camp's a detour, bro. How long till your wave hits?",
        "Who's catching lane while you farm smalls? Please say somebody.",
        "Smalls soon. Shove first so the other guy has homework.",
        "If you're walking past smalls, take them. Don't commute.",
        "Check the next wave. You got time for smalls or just optimism?",
        "Smalls are coming up. Spend the gap between waves, genius.",
        "One camp on the way back. That's it. You're employed in lane.",
        "Small camps soon. If they're pushing, stay and take the free creeps.",
        "Clear, camp, back to lane. The last part's important, apparently.",
        "Smalls soon. Save your dash for the way out, please.",
        "Before smalls, look at your partner. Are you leaving them one versus two?",
        "Small camp or a full wave? Please don't make me explain math.",
        "You want smalls? Buy yourself time with a shove.",
        "Smalls soon. Check the map before you farm with your back turned.",
        "Farm the nearby smalls if lane's covered. Nearby, bro. Nearby.",
    ),
    "Surface boxes": (
        "Boxes soon. Break the ones on your route and keep moving.",
        "Got a gap between waves? Check the boxes on your way back.",
        "Boxes are a bonus. Don't lose lane shopping for furniture.",
    ),
    "Sinner’s Sacrifice": (
        "Sinner's at eight. Check both entrances before you start punching.",
        "Eight minutes, Sinner's. Clear your wave first, bro.",
        "Sinner's at eight. Who can help if you get jumped?",
    ),
    "Bridge buffs": (
        "Okay, okay. Bridge soon. Check who can follow before you donate a fucking objective.",
        "Bridge soon. Clear the wave, bro. Walking in blind makes no fucking sense.",
    ),
    "gank": (
        "Two angles, bro! Break sight. Now!",
        "Stop, stop! Cut one angle and fall back!",
    ),
    "guardian": (
        "Can the wave reach their Guardian? Take the damage if it's safe.",
    ),
    "wave": ("Creeps first, bro. Dying for a deny is a brain-dead trade.",),
    "push_walker": ("Walker pressure. Use the wave, please. Why the fuck chase?",),
    "guardian_defense": ("Clear their creeps at our Guardian, bro. From cover.",),
    "fight": ("Okay, listen. Where's your exit if that fight goes to shit?",),
}


from fast_full_tilt import OBJECTIVES
for _event, _choices in OBJECTIVES.items():
    VARIANTS[_event] += _choices
VARIANTS["Sinner's Sacrifice"] = VARIANTS["Sinner’s Sacrifice"]


def objective_line(event, folder):
    return rotating_line((LINES[event][1], *VARIANTS.get(event, ())), folder)


def rotating_line(choices, folder):
    # Persist across games, independently of the match-scoped coaching history.
    from pathlib import Path
    from fast_reactions import shuffle_cycle
    import hashlib
    key = hashlib.sha256(choices[0].encode()).hexdigest()[:16]
    path = Path(folder) / f"rotation-{key}.json"
    try:
        state = json.loads(path.read_text())
        order, history = state["order"], state["history"]
        if not all(isinstance(v, list) and all(isinstance(x, str) for x in v)
                   for v in (order, history)) or len(set(order)) != len(order):
            raise ValueError
        order = [x for x in order if x in choices]
        # Upgrades add scripts mid-cycle. Mix them in without resurrecting
        # already heard material or breaking the half-deck exclusion.
        import random
        for line in choices:
            if line not in order and line not in history:
                order.insert(random.randrange(len(order) + 1), line)
    except (OSError, ValueError, KeyError, TypeError):
        try:
            past = json.loads((path.parent / "objective-history.json").read_text())
            history = [x for x in past if x in choices]
        except (OSError, ValueError, TypeError):
            history = []
        order = list(shuffle_cycle([x for x in choices if x not in history], []))
    if not order:
        order = list(shuffle_cycle(choices, history))
    line = order.pop(0)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(order=order, history=(history + [line])[-len(choices):])))
        tmp.replace(path)
    except OSError:
        pass
    return line


def callout(cue, counts):
    level, base = LINES[cue]
    variants = (base, *VARIANTS.get(cue, ()))
    from fast_reactions import shuffle_cycle
    order, recent = counts.setdefault(cue, ([], []))
    if not order:
        order.extend(shuffle_cycle(variants, recent))
    line = order.pop(0)
    recent.append(line)
    del recent[:-len(variants)]
    return level, line


def repeated_play(line, history, clock):
    import re
    def subject(text):
        text = text.lower()
        if re.search(r"\b(shop\w*|buying|shopping)\b", text) and re.search(
                r"\b(push\w*|wave|structure|tower|pressure|creeps)\b", text):
            return "shop versus push"
        if re.search(r"\b(urn|camps?|neutral\w*)\b", text):
            return "farm object"
        return " ".join(re.findall(r"[a-z]+", text))
    topic = subject(line)
    limit = 45 if topic == "farm object" else 120
    return any(a.get("kind") in ("analysis", "defense", "answer")
               and type(a.get("clock")) is int and 0 <= clock - a["clock"] < limit
               and subject(a["line"]) == topic for a in reversed(history))


def lesson_limit(issue, history, clock):
    from fast_memory import LESSONS
    return issue in LESSONS and sum(
        a.get("kind") == "analysis" and a.get("topic") == issue
        and type(a.get("clock")) is int and 0 <= clock - a["clock"] <= 180
        for a in history
    ) >= 2


from functools import lru_cache


@lru_cache(maxsize=1)
def _map_names():
    import re
    from fast_matchup import TIPS
    names = sorted((*TIPS, "blue", "green", "yellow", "guardian", "walker"), key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(map(re.escape, names)) + r")\b", re.I)


@lru_cache(maxsize=1024)
def map_template(line):
    return _map_names().sub("_", line.casefold())


def varied(choices, history):
    """Rotate by least recently heard, including across worker restarts."""
    import random
    template = map_template
    last = {item["line"]: i for i, item in enumerate(history)}
    patterns = {template(item["line"]): i for i, item in enumerate(history)}
    def rank(line):
        return patterns.get(template(line), -1), last.get(line, -1)
    oldest = min(map(rank, choices))
    return random.choice([line for line in choices if rank(line) == oldest])


def map_line(choices, history):
    """Prefer unheard approved clips, then synthesize unheard alternatives."""
    import hashlib
    from pathlib import Path
    from fast_board_lines import approved_takes
    root = Path(__file__).parent / "private/fast"
    # A new name or lane does not make the same punchline new.
    recent = {map_template(a["line"]) for a in history}
    fresh_lines = [s for s in choices if map_template(s) not in recent]
    if not fresh_lines:
        return varied(choices, history)
    available = []
    takes = approved_takes(root)
    for line in fresh_lines:
        key = hashlib.sha256(f"2:{line}".encode()).hexdigest()
        if any((root / "reactions-v2" / f"{key}-{take}.wav").exists()
               for take in takes):
            available.append(line)
    return varied(available or fresh_lines, history)


def map_change_tip(sightings, prior, frame, history=()):
    """Compare positive sightings in the same life. A zone isn't combat range."""
    if not sightings or not prior or not 0 < frame["clock"] - prior["clock"] <= 28:
        return None
    if any(prior[k] != frame[k] for k in ("life", "gap")):
        return None
    def zones(rows, team):
        return {p["hero"]: p["zone"] for p in rows if p["team"] == team}
    old = zones(prior["seen"], "self")
    own = zones(sightings, "self")
    if len(old) != 1 or len(own) != 1:
        return None
    zone = next(iter(own.values()))
    if next(iter(old.values())) != zone:
        return None
    for team in ("enemy", "ally"):
        before = zones(prior["seen"], team)
        for hero, here in zones(sightings, team).items():
            if hero not in before or before[hero] == here:
                continue
            if team == "enemy" and here == zone:
                return "enemy arrival", varied((
                    f"{hero} showed on your side. Check the flank before you push.",
                    f"{hero} rotated over. Where's your exit, genius?",
                    f"{hero} came across. Don't give them two angles for free.",
                    f"Hello? {hero} just showed over here. Check your side.",
                    f"{hero} moved in. Look behind you before you commit, bro.",
                ), history)
            if team == "ally" and here == zone:
                return "ally arrival", varied((
                    f"{hero} rotated your way. Can you time the next push together?",
                    f"{hero} came over. Look for the two-man play, bro.",
                    f"{hero} moved your way. Wait for the follow-up, please.",
                    f"Okay, {hero} rotated. Can we actually sync the next wave?",
                    f"{hero} came across. Check their angle before you go in.",
                ), history)
            if team == "ally" and before[hero] == zone:
                return "ally left", varied((
                    f"{hero} moved away. Check who's covering you before you commit.",
                    f"{hero} rotated out. Who's backing you up now?",
                    f"Okay, {hero} left. Recount before you start some shit.",
                    f"{hero} peeled away. Don't count on that follow-up, bro.",
                    f"{hero} rotated off. Check your numbers before the next peek.",
                ), history)


class Schedule:
    def __init__(self):
        self.seen = set()
        self.wave_count = 0
        self.last = -100

    def check(self, state, now, enabled):
        if (
            not enabled
            or not eligible(state)
            or (state["observation"].get("hp") or 0) <= 100
        ):
            return None
        t = state["observation"]["clock"]
        if now - self.last < 12:
            return None
        event = opportunity(t)
        if event and 4 <= event[0] - t <= 18:
            key, name = event[:2]
        elif 8 <= t <= 16:
            key, name = 0, "opening"
        elif t >= 45 and 4 <= (-t) % wave_interval(t) <= 8 and now - self.last >= 55:
            key = ("wave", t + (-t) % wave_interval(t))
            name = ("creeps", "rotate", "lane")[self.wave_count % 3]
        else:
            return None
        if key in self.seen:
            return None
        self.seen.add(key)
        if isinstance(key, tuple):
            self.wave_count += 1
        self.last = now
        return name


def sequence(frames, state, now):
    valid = [
        f
        for f in frames
        if f["session"] == state["session"]
        and f["life"] == state["events"]
        and f["gap"] == state["gaps"]
        and 0 <= now - f["stamp"] <= 7
        and type(f.get("clock")) is int
    ]
    if not valid or not fresh(valid[-1], state) or type(valid[-1].get("hp")) is not int:
        return []
    last = valid[-1]
    if last["clock"] - valid[0]["clock"] not in range(3, 9):
        return []
    choices = [f for f in valid if valid[0]["clock"] < f["clock"] < last["clock"]]
    if not choices:
        return []
    middle = min(
        choices, key=lambda f: abs(f["stamp"] - (valid[0]["stamp"] + last["stamp"]) / 2)
    )
    if not valid[0]["clock"] < middle["clock"] < last["clock"]:
        return []
    return [valid[0], middle, last]


class WakeGate:
    """Pace bursts while reserving most of the 90 calls for later fights."""

    def __init__(self):
        self.last = -100
        self.refill = None
        self.credit = 4.0
        self.damage = False

    def reason(self, frames, state, now):
        if self.refill is None:
            self.refill = now
        self.credit = min(4.0, self.credit + max(0, now - self.refill) / 20)
        self.refill = now
        hp = state["observation"]["hp"]
        earlier = (state.get("recent_hp") or {}).get("hp")
        damage = earlier is not None and earlier - hp >= 100
        if not damage:
            self.damage = False
        if not frames or now - self.last < 7:
            return None
        if any(
            f.get("map_change") and f["stamp"] > self.last
            and 0 <= now - f["stamp"] <= 3
            and f["life"] == state["events"] and f["gap"] == state["gaps"]
            and f["session"] == state["session"] for f in reversed(frames)
        ):
            # Spend the existing 90-check allowance preferentially on map changes.
            if self.credit >= 1 or now - self.last >= 12:
                return "map+damage" if damage else "map"
        if self.credit < 1:
            return None
        # Reserve a credit for map changes ahead of ordinary camera motion.
        if self.credit < 2 and not damage and frames[-1].get("map_panel"):
            return None
        moving = any(
            f.get("motion")
            and f["stamp"] > self.last
            and 0 <= now - f["stamp"] <= 1.6
            and f["life"] == state["events"]
            and f["gap"] == state["gaps"]
            and f["session"] == state["session"]
            for f in reversed(frames)
        )
        if not moving and not (damage and not self.damage):
            return None
        return (
            "motion+damage" if moving and damage else "motion" if moving else "damage"
        )

    def used(self, now, reason):
        self.last = now
        self.credit = max(0.0, self.credit - 1)
        self.damage = "damage" in reason


def player_opening(frames, state, hero, history):
    if (not hero or state["observation"]["clock"] > 480 or len(frames) < 3
            or any(str(a.get("topic")).startswith(("opening:", "matchup:", "rail:")) for a in history)):
        return None
    recent = frames[-3:]
    if not fresh(recent[-1], state) or not .25 <= recent[-1]["stamp"]-recent[0]["stamp"] <= 2:
        return None
    lane = (recent[-1].get("position") or {}).get("lane")
    if lane not in ("yellow", "green", "blue") or any(
            (f.get("position") or {}).get("lane") != lane or f["session"] != state["session"]
            or f["life"] != state["events"] or f["gap"] != state["gaps"] for f in recent):
        return None
    return "opening:" + lane, varied((
        f"{hero}, {lane} lane. Pick your exit before you take the first peek.",
        f"{hero} on {lane}. Find cover where you can still secure souls.",
        f"Okay, {hero}. You're on {lane}. Check your partner before you commit.",
    ), history)


class Watch:
    def __init__(self, model, replay, player=None, memory=None):
        self.player = player
        self.memory = memory
        self.p = subprocess.Popen(
            [".venv/Scripts/python.exe", "fast_watch.py", model],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.enabled = json.loads(self.p.stdout.readline())["timers"]
        self.portraits = None
        if memory and os.path.isfile("private/fast/portraits/index.json"):
            self.portraits = subprocess.Popen(
                [".venv/Scripts/python.exe", "-u", "fast_portraits.py"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
            self.local_pool = ThreadPoolExecutor(max_workers=1)
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.replay = replay
        self.sent = 0
        self.feed_sent = 0
        self.new_match(initial=True)

    def wording(self, history):
        return getattr(self.memory, "past_wording", []) + list(history)

    def new_match(self, initial=False):
        from fast_feed import Feed
        from fast_badges import Awards

        if not initial:
            if getattr(self, "director", None):
                self.director.reset()
            with self.replay.lock:
                self.replay.frames.clear()
        self.awards = Awards()
        self.feed = Feed(self.player)
        self.local_job = None
        self.last_local = self.last_strip = -100
        self.board_result = None
        self.lane_tips = {}
        self.intro_retry = None
        self.intro_check = 0
        self.schedule = Schedule()
        self.pending = None
        self.gate = WakeGate()
        self.last = -100
        self.feed_start = None
        self.line = None
        self.cooldown = {}
        self.counts = {}
        self.map_turns = 0
        self.last_lane_scan = -100
        self.followup = None
        self.stamp = None

    def check(self, frame):
        started = time.perf_counter()
        if isinstance(frame, list) and frame:
            from fast_scene import worker_frame
            lane = frame[-1].get("lane_scan")
            frame = [worker_frame(f, strip=i == len(frame)-1, lane=lane)
                     for i, f in enumerate(frame)]
        print(json.dumps(frame), file=self.p.stdin, flush=True)
        result = json.loads(self.p.stdout.readline())
        result["_worker_ms"] = round((time.perf_counter() - started) * 1000)
        print(
            "Vision result",
            result.get("detected"),
            result.get("cue"),
            "worker_ms",
            round((time.perf_counter() - started) * 1000),
            flush=True,
        )
        return result

    def local_read(self, frame, include_strip, locked=()):
        packet = dict(session=frame["session"], clock=frame["clock"], scene=frame.get("jpeg"),locked=locked,strip=frame.get("roster_strip") if include_strip else None)
        print(json.dumps(packet), file=self.portraits.stdin, flush=True)
        return frame, json.loads(self.portraits.stdout.readline())

    def poll(self, state, now):
        if getattr(self, "portraits", None) and self.portraits.poll() is None:
            if self.local_job and self.local_job.done():
                try:
                    local_frame, report = self.local_job.result()
                    board = self.memory.portrait_result(local_frame,report)
                    if board:
                        self.board_result = (local_frame,board,report.get("tips",{}))
                        from fast_lane_memory import track_tip
                        if not hasattr(self,"lane_tips"):
                            self.lane_tips={}
                        track_tip(self.lane_tips,board,report.get("tips",{}))
                        if os.getenv("FASTCOACH_PLAYTEST")=="1":
                            print(json.dumps(dict(kind="local_map",clock=board["clock"],
                                age_ms=round(1000*(now-local_frame["stamp"])),lane=board["lane"],
                                candidates=len(report["icons"]),confirmed=list(board["confirmed"]),
                                pressure=board["pressure"])),flush=True)
                except (OSError, ValueError):
                    print("Local portrait reader unavailable", flush=True)
                self.local_job = None
            if self.local_job is None and now - self.last_local >= .65:
                frames = self.replay.snapshot()
                if frames and frames[-1].get("map_panel") and fresh(frames[-1], state):
                    self.last_local = now
                    with self.memory.lock:
                        locked = tuple(self.memory.data.get("local_slots") or ()) if self.memory.data.get("locked_hero") else ()
                        complete = self.memory.data.get("locked_hero") and len(locked) == 12 and all(locked)
                    include_strip = not complete and now - self.last_strip >= 2 and bool(frames[-1].get("roster_strip"))
                    if include_strip:
                        self.last_strip=now
                    self.local_job = self.local_pool.submit(self.local_read, frames[-1],include_strip,locked)
        if not eligible(state) or (state["observation"].get("hp") or 0) <= 100:
            return None
        if hasattr(self, "awards"):
            award = self.awards.check(self.replay.snapshot(), state, now)
            if award:
                role, frame = award
                self.last, self.stamp, self.line = now, frame["stamp"], None
                self.followup = (now, state["events"], state["gaps"], role)
                if self.memory:
                    self.memory.event(role, frame["clock"])
                print("Personal HUD award", role, frame["clock"], flush=True)
                return role
        if (not getattr(self, "director", None) and getattr(self, "portraits", None) and now-self.last >= 9
                and state["observation"]["clock"] <= 480 and not (self.pending and self.pending.done())):
            with self.memory.lock:
                locked = self.memory.data.get("locked_hero")
            if locked:
                frames = self.replay.snapshot()
                call = player_opening(frames, state, locked, self.memory.playback())
                if call:
                    self.issue, self.line = call
                    self.last, self.stamp = now, frames[-1]["stamp"]
                    return "analysis"
        if self.pending and self.pending.done():
            job, self.pending = self.pending, None
            try:
                result = job.result()
            except (OSError, ValueError):
                self.sent = 90
                print("Visual reader unavailable, stopping further visual turns", flush=True)
                return None
            if os.environ.get("FASTCOACH_PLAYTEST") == "1":
                print(json.dumps(dict(
                    kind="vision_review", at=time.time(), session=state["session"],
                    clock=self.frame["clock"], turn=self.sent, trigger=getattr(self, "trigger", None),
                    worker_ms=result.get("_worker_ms"), age_ms=round((now-self.frame["stamp"])*1000),
                    life_ok=self.frame["life"] == state["events"], gap_ok=self.frame["gap"] == state["gaps"],
                    cue=result["cue"], model_choice=result.get("detected"), issue=result.get("issue"),
                    change=result.get("change"), lanes=result.get("lanes"), defense=result.get("defense"),
                    matched_hud=result.get("sightings") is not None,
                    hero=result.get("controlled_hero"), sightings=len(result.get("sightings") or []),
                    contacts=result.get("contacts"), lane=result.get("player_lane"),
                    local_marker=self.frame.get("position"),
                    partners=result.get("partners"), opponents=[o["hero"] for o in result.get("opponents", [])],
                    allies=result.get("visible_allies"), threats=[o["hero"] for o in result.get("visible_enemies", [])],
                    lesson=result.get("lesson"), rejected=result.get("reason"),
                )), flush=True)
            print(
                "Visual check",
                result.get("detected"),
                result["cue"],
                "age",
                round(now - self.frame["stamp"], 1),
                flush=True,
            )
            if result["cue"] == "feed":
                if (
                    self.frame["life"] == state["events"]
                    and self.frame["gap"] == state["gaps"]
                    and now - self.frame["stamp"] < 9
                ):
                    context = self.memory.context(state) if self.memory else {}
                    hero = context.get("controlled_hero")
                    role = self.feed.accept(result["row"], now, hero, context.get("roster"))
                    print("Feed identity", hero or "tag only", "rows",
                          len(result["row"].get("rows", [])), flush=True)
                    print(
                        "Feed attribution",
                        self.feed.reason,
                        "frame_ms",
                        round(1000 * (now - self.frame["stamp"])),
                        flush=True,
                    )
                    if role:
                        if self.memory:
                            self.memory.event(role, self.frame["clock"])
                            self.followup = (now, state["events"], state["gaps"], role)
                        self.stamp = self.frame["stamp"]
                        self.line = None
                        self.last = now
                        return role
                else:
                    print("Feed attribution stale_or_life_changed", flush=True)
                return None
            map_tip = None
            if getattr(self, "memory", None) and 0 <= now - self.frame["stamp"] < 8:
                prior = self.memory.latest_map()
                played = self.memory.playback()
                if result.get("line") and (
                        repeated_play(result["line"], played, self.frame["clock"])
                        or lesson_limit(result.get("issue"), played, self.frame["clock"])):
                    print("Suppressed repeated play", self.frame["clock"], flush=True)
                    result["cue"] = "skip"
                self.memory.review(self.frame, result)
                if result.get("opponents") and self.frame["clock"] <= 480:
                    self.intro_retry = (self.frame["clock"], self.frame["life"], self.frame["gap"])
                if self.frame["life"] == state["events"] and self.frame["gap"] == state["gaps"]:
                    d = result.get("defense")
                    if d and now - self.frame["stamp"] < 6.5:
                        from fast_defense import lines
                        issue = f"defense:{d['lane']}:{d['target']}"
                        if now >= self.cooldown.get(issue, 0):
                            choices = lines(d["lane"], d["target"], d["player"])
                            self.issue = issue
                            self.line = varied(choices, self.wording(played))
                            self.cooldown[issue] = now + 30
                            self.last, self.stamp = now, self.frame["stamp"]
                            print("Structure pressure", issue, d["player"], flush=True)
                            return "defense"
                    if result.get("lanes") and now - self.frame["stamp"] < 6.5 and now - self.last >= 7:
                        from fast_lane_state import opportunities
                        from fast_defense import wave_lines
                        previous = self.memory.previous_lanes(self.frame)
                        for lane, kind in opportunities(result["lanes"], previous):
                            issue = f"lane:{lane}:{kind}"
                            if now < self.cooldown.get(issue, 0):
                                continue
                            self.issue = issue
                            self.line = varied(wave_lines(lane, kind), self.wording(played))
                            self.cooldown[issue] = now + 55
                            self.last, self.stamp = now, self.frame["stamp"]
                            print("Lane change", issue, flush=True)
                            return "analysis"
                    map_tip = map_change_tip(result.get("sightings"), prior, self.frame, self.wording(played))
                if ((result.get("opponents") or result.get("detected") == "lane")
                        and self.frame["life"] == state["events"] and self.frame["gap"] == state["gaps"]
                        and now - self.last >= (3 if result.get("opponents") else 7)):
                    from fast_laning import lane_call
                    tip = lane_call(result, self.memory.playback(), state["observation"]["clock"],
                                    lambda choices, heard: varied(choices, self.wording(heard)))
                    if tip and now >= self.cooldown.get(tip[0], 0):
                        self.issue, self.line = tip
                        if self.issue == "laning:crossfire":
                            from fast_laning import LESSONS
                            self.line = rotating_line(LESSONS["crossfire"],
                                os.path.join(os.path.dirname(__file__), "private", "fast"))
                        self.cooldown[self.issue] = now + (12 if self.issue.startswith("matchup:") else 38)
                        self.last, self.stamp = now, self.frame["stamp"]
                        print("Lane coaching", self.issue, flush=True)
                        return "analysis"
            cue = result.get("topic", "")
            issue = result.get("issue")
            key = issue if issue and issue not in ("none", "other") else cue
            if (
                result["cue"] == "coach"
                and cue
                and result.get("line")
                and now - self.frame["stamp"] < 8
                and self.frame["life"] == state["events"]
                and self.frame["gap"] == state["gaps"]
                and now - self.last >= 7
                and self.cooldown.get(cue, 0) < now
                and self.cooldown.get(key, 0) < now
            ):
                self.cooldown[key] = now + 38
                self.cooldown[cue] = now + 38
                self.last = now
                self.stamp = self.frame["stamp"]
                self.line = result["line"]
                self.issue = key
                return "analysis"
            if (map_tip and now - self.last >= 8 and self.cooldown.get(map_tip[0], 0) < now
                    and result.get("change") != "recovering"):
                self.issue, self.line = map_tip
                self.cooldown[self.issue] = now + 50
                self.last, self.stamp = now, self.frame["stamp"]
                print("Map rotation", self.issue, flush=True)
                return "analysis"
        # A matchup can arrive while another cue is speaking or while a
        # defense call wins. Recover it from revalidated, same-life memory.
        retry = getattr(self, "intro_retry", None)
        if retry and now - self.last >= 4 and now >= getattr(self, "intro_check", 0):
            clock, life, gap = retry
            if (life != state["events"] or gap != state["gaps"]
                    or not 0 <= state["observation"]["clock"] - clock <= 30):
                self.intro_retry = None
            else:
                from fast_laning import missed_intro
                self.intro_check = now + 1
                call = missed_intro(self.memory.context(state), self.memory.playback(),
                                    self.cooldown, now)
                if call:
                    self.issue, self.line = call
                    self.cooldown[self.issue] = now + 12
                    self.last = self.stamp = now
                    return "analysis"
        # Only catalog-verified objective windows. No periodic wave reminders.
        if getattr(self, "enabled", False) and now - self.last >= 12 and opportunity(state["observation"]["clock"]):
            event = self.schedule.check(state, now, True)
            if event in ("Bridge buffs", "Small camps", "Surface boxes", "Sinner’s Sacrifice", "Sinner's Sacrifice"):
                self.last = self.stamp = now
                self.issue = "objective:" + event
                self.line = objective_line(event, os.path.join(os.path.dirname(__file__), "private", "fast"))
                print("Objective window", event, flush=True)
                return "analysis"
        if getattr(self,"board_result",None) and now-self.last >= (3 if getattr(self,"lane_tips",None) else 8):
            import fast_board
            frame,board,tips=self.board_result
            self.board_result=None
            if (frame["session"]==state["session"] and frame["life"]==state["events"]
                    and frame["gap"]==state["gaps"] and 0<=now-frame["stamp"]<2
                    and 0<=state["observation"]["clock"]-frame["clock"]<=2):
                from fast_lane_memory import tip
                history=self.memory.playback()
                choice = fast_board.choose(board, tips, history, self.cooldown, now,
                                           lambda choices, heard: map_line(choices, self.wording(heard)))
                if board["clock"] > 120:
                    getattr(self, "lane_tips", {}).clear()
                elif not choice or not choice[0].startswith(("defense:","radar:base","radar:pressure:","radar:pair","radar:enemy:")):
                    choice=tip(self.lane_tips,board,history,self.cooldown,now) or choice
                if choice and (now - self.last >= 8 or choice[0].startswith(("lane-threat:", "radar:enemy:"))):
                    self.issue,self.line,delay=choice
                    self.cooldown[self.issue]=now+delay
                    self.last,self.stamp=now,frame["stamp"]
                    print("Local map cue",self.issue,board["clock"],flush=True)
                    return "defense" if self.issue.startswith("defense:") else "analysis"
        if not self.pending and self.sent < 90:
            snapshot = self.replay.snapshot()
            reason = self.gate.reason(snapshot, state, now)
            if getattr(self, "followup", None):
                at, life, gap, role = self.followup
                if life != state["events"] or gap != state["gaps"] or now - at > 12:
                    self.followup = None
                elif not reason and now - at >= 4 and now - self.gate.last >= 7:
                    reason = "conversion"
            if (not reason and getattr(self, "memory", None) and self.sent < 5
                    and now - self.gate.last >= 7 and not self.memory.context(state).get("controlled_hero")):
                reason = "identity"
            if (hasattr(self, "last_lane_scan") and self.memory and 15 <= state["observation"]["clock"] <= 120
                    and now - self.gate.last >= 7 and not getattr(self, "followup", None)):
                introduced = any(str(a.get("topic")).startswith(("matchup:", "lane-threat:"))
                                 or (str(a.get("topic")).startswith("brief:{")
                                     and json.loads(a["topic"][6:])["enemies"])
                                 for a in self.memory.playback())
                interval = 32 if introduced else (8 if state["observation"]["clock"] <= 120 else 15)
                if now - self.last_lane_scan >= interval:
                    reason = "lane-scan"
            frames = sequence(snapshot, state, now) if reason else []
            map_first = frames and reason.startswith("map")
            # Pace the feed budget across the match. A burst of unrelated
            # eliminations must not exhaust the later map or feed allowance.
            if getattr(self, "feed_start", None) is None:
                self.feed_start = now
            feed_limit = min(36, 5 + int((now - self.feed_start) / 30))
            feed = (
                self.feed.candidate(snapshot, state, now)
                if not map_first and reason not in ("conversion", "lane-scan") and hasattr(self, "feed") and self.feed_sent < feed_limit
                else None
            )
            if feed:
                self.feed_sent += 1
                self.trigger = "feed"
                self.frame = feed
                self.pending = self.pool.submit(
                    self.check, {"kind": "feed", "jpeg": feed["feed"]}
                )
                self.sent += 1
                print("Luna wake feed", self.sent, flush=True)
                return None
            if frames:
                if map_first:
                    # The movement may fall between the three selected frames.
                    frames[-1] = {**frames[-1], "map_change": True}
                self.frame = frames[-1]
                if getattr(self, "memory", None):
                    from fast_memory import teaching_context
                    context = teaching_context(self.memory.context(state), self.memory.playback())
                    if getattr(self, "followup", None) and now - self.followup[0] >= 4:
                        context["conversion_check"] = self.followup[3]
                        self.followup = None
                    frames[-1] = {**frames[-1], "match_memory": context}
                    if reason == "lane-scan":
                        self.last_lane_scan = now
                        frames[-1]["lane_scan"] = True
                    if map_first:
                        self.map_turns += 1
                        if self.map_turns % 2 == 0 and self.map_turns >= 4 and not context.get("conversion_check"):
                            frames[-1]["map_only"] = True
                            frames[-1]["match_memory"] = {k: context[k] for k in ("match_epoch","controlled_hero","roster","opening_lane","local_sightings") if k in context}
                            reason = "map-lanes"
                    if reason == "identity":
                        frames[-1]["identity_check"] = True
                    if not frames[-1].get("map_only"):
                        skill = context.get("teaching_focus", {}).get("skill")
                        if skill:
                            print("Teaching focus", skill, self.frame["clock"], flush=True)
                self.trigger = reason
                self.pending = self.pool.submit(self.check, frames)
                self.gate.used(now, reason)
                self.sent += 1
                print(
                    "Luna wake",
                    reason,
                    self.sent,
                    "frame age ms",
                    round((now - self.frame["stamp"]) * 1000),
                    flush=True,
                )
        return None

    def close(self):
        if getattr(self, "portraits", None):
            self.local_pool.shutdown(wait=True)
            self.portraits.stdin.close()
            self.portraits.wait(timeout=5)
            self.portraits.stdout.close()
        self.pool.shutdown(wait=True)
        self.p.stdin.close()
        self.p.wait(timeout=8)
        self.p.stdout.close()


def playback_blocks(stream):
    for piece in stream:
        for offset in range(0, len(piece), 2880):
            yield piece[offset : offset + 2880]
