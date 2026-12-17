"""Local event decisions and bounded, session-scoped pre-death game images."""

import threading
import time
from collections import deque

from fast_scene import eligible, fresh, request_scene

DELIVERY = {"danger": 5, "drop": 3, "again": 4}


def crowded_reaction(event, clock, history):
    """Keep low-priority chatter out of a conversation or a kill call."""
    if event not in ("drop", "recovered") or type(clock) is not int:
        return False
    return any(
        item.get("kind") in ("answer", "kill", "assist")
        and type(item.get("clock")) is int
        and 0 <= clock - item["clock"] <= 4
        for item in history[-5:]
    )


class ReactionCache(dict):
    def __init__(self, render, folder):
        from fast_reactions import BANK, Deck

        super().__init__()
        self.deck = Deck(folder)
        self.audio_dir = self.deck.path.parent / "reactions-v2"
        self.picks = {}
        prefs = self.deck.path.parent / "lab" / "cuda06" / "approved.json"
        if prefs.exists():
            import json
            picks = json.loads(prefs.read_text())
            self.picks = picks.get("qwen", {})
        self.hits = 0
        self.render = render
        for event in BANK:
            self.prime(event)

    def cached(self, text, level=2):
        import hashlib
        if not text:
            return False
        key = hashlib.sha256(f"{level}:{text}".encode()).hexdigest()
        takes = self.picks.get(str(level), [])
        if not takes:
            return any(self.audio_dir.glob(key + "-take*.wav"))
        return any((self.audio_dir / f"{key}-{take}.wav").is_file() for take in takes)

    def synthesize(self, text, level=2):
        from fast_levels import levelled
        import hashlib
        import numpy as np

        # Reuse separately approved location, partner and matchup recordings.
        marker = "You're laning against "
        if marker in text and not text.startswith(marker):
            lead, tip = text.split(marker, 1)
            parts = [s.strip() + "." for s in lead.strip().split(". ") if s.strip()]
            parts = [s.rstrip(".") + "." for s in parts]
            parts.append(marker + tip)
            return np.concatenate([block for s in parts for block in
                                   (self.synthesize(s, level), np.zeros(1680, dtype=np.float32))][:-1])

        key = hashlib.sha256(f"{level}:{text}".encode()).hexdigest()
        # Probe exact approved filenames instead of enumerating >1000
        # WAVs for every reaction. Keep legacy banks without a picks file.
        allowed = self.picks.get(str(level), [])
        paths = ([(self.audio_dir / f"{key}-{take}.wav", allowed) for take in allowed]
                 if allowed else [(p, []) for p in self.audio_dir.glob(key + "-take*.wav")])
        # Alternate approved recordings when the script comes back around.
        last = self.deck.data.setdefault("_last_take", {})
        if not isinstance(last, dict):
            self.deck.data["_last_take"] = last = {}
        if len(paths) > 1:
            import random
            random.shuffle(paths)
            paths.sort(key=lambda pair: pair[0].name == last.get(key))
        for path, allowed in paths:
            if not path.is_file() or (allowed and path.stem.split("-")[-1] not in allowed):
                continue
            import soundfile as sf
            try:
                pcm, rate = sf.read(path, dtype="float32")
            except (OSError, RuntimeError, ValueError):
                continue
            if (rate == 24000 and pcm.ndim == 1 and 8400 < pcm.size < 240000
                    and np.isfinite(pcm).all() and abs(pcm).max() > .005
                    and np.count_nonzero(abs(pcm) >= .999) < 5):
                last[key] = path.name
                self.hits += 1
                return levelled(pcm)
        # Prepare the next shuffled take before playback, including urgent calls.
        pcm = np.concatenate(list(self.render({"level": level, "text": text})))
        if not pcm.size or not np.isfinite(pcm).all() or np.max(abs(pcm)) < 0.001:
            raise ValueError("Invalid reaction audio")
        return levelled(pcm)

    def prime(self, event):
        from fast_reactions import BANK

        if event not in self:
            self[event] = self.synthesize(
                BANK[event][self.deck.data[event][0]], DELIVERY.get(event, 2)
            )

    def take(self, event):
        self.prime(event)
        return self.deck.take(event), self.pop(event)


def cache(render, folder=None):
    if folder is None:
        from codex_coach import PRIVATE

        folder = PRIVATE / "fast"
    return ReactionCache(render, folder)


def running(state, session):
    return (
        state.get("session") == session
        and state.get("mode") == "practice"
        and state.get("live") is True
        and not (state.get("coach") or {}).get("connected")
    )


def health_only(state):
    row = state.get("observation") or {}
    return (
        running(state, state.get("session"))
        and row.get("status") == "partial"
        and not state.get("banner_confirmed")
        and row.get("respawn_banner") is None
        and type(row.get("hp")) is int and row["hp"] > 0
    )


def death_clock(state):
    fight = state.get("last_respawn") or {}
    if fight.get("status") == "observed":
        return fight.get("first_banner_clock")
    return None


def history(frames, state, now):
    clock = death_clock(state)
    if type(clock) is not int or not state.get("banner_confirmed"):
        return []
    keep = [
        f
        for f in frames
        if f["session"] == state["session"]
        and f["life"] == state["events"] - 1
        and f["gap"] == state["gaps"]
        and 0 <= now - f["stamp"] <= 9
        and 0 <= clock - f["clock"] <= 8
    ]
    if not keep or now - keep[-1]["stamp"] > 3:
        return []
    last = keep[-1]
    if last["clock"] - keep[0]["clock"] < 2:
        return [last]
    mid = min(keep, key=lambda f: abs(f["clock"] - last["clock"] + 3))
    if mid["clock"] in (keep[0]["clock"], last["clock"]):
        return [keep[0], last]
    return [keep[0], mid, last]


class Events:
    def __init__(self, state):
        self.watch = None
        self.session = state["session"]
        self.count = state["events"]
        self.sample = state["sample"]
        self.low = self.high = 0
        self.gaps = state["gaps"]
        self.warned = False
        self.last_warn = self.last_drop = self.last_death = -1000
        self.previous = None
        self.memory = None

    def update(self, state, now):
        if (
            not running(state, self.session)
            or state["sample"] < self.sample
            or state["events"] < self.count
        ):
            return "stop"
        if self.sample == state["sample"]:
            return None
        if self.memory is not None:
            memory = self.memory
            before = getattr(memory, "data", None)
            memory.observe(state)
            if getattr(memory, "data", None) is not before:
                watch = self.watch
                self.__init__(state)
                self.memory, self.watch = memory, watch
                if watch is not None:
                    watch.new_match()
                return "match_reset"
            if type(getattr(memory, "rollback", None)) is int:
                self.sample = state["sample"]
                return "match_reset"
        if state["sample"] != self.sample + 1 or self.gaps != state["gaps"]:
            self.low = self.high = 0
            self.previous = None
        self.gaps = state["gaps"]
        self.sample = state["sample"]
        if state["events"] > self.count:
            self.count = state["events"]
            self.low = self.high = 0
            self.warned = False
            self.previous = None
            if state.get("banner_confirmed"):
                key = "again" if now - self.last_death < 90 else "death"
                self.last_death = now
                return key
        hp = state["observation"].get("hp")
        if not (eligible(state) or health_only(state)) or type(hp) is not int or hp <= 0:
            self.previous = None
            self.low = self.high = 0
            return None
        self.low = self.low + 1 if hp <= 100 else 0
        self.high = self.high + 1 if hp >= 200 else 0
        previous = self.previous
        self.previous = hp
        if self.low >= 2 and not self.warned and now - self.last_warn >= 18:
            self.warned = True
            self.last_warn = now
            return "danger"
        if self.warned and self.high >= 2:
            self.warned = False
            if 3 < now - self.last_warn < 20:
                return "recovered"
        earlier = (state.get("recent_hp") or {}).get("hp")
        if (
            not self.warned
            and hp > 100
            and earlier
            and previous
            and max(hp, previous) <= earlier * 0.68
            and earlier - max(hp, previous) >= 140
            and now - self.last_drop >= 50
            and now - self.last_warn > 10
        ):
            self.last_drop = now
            return "drop"
        if (
            self.watch
            and eligible(state)
            and now - max(self.last_warn, self.last_drop, self.last_death) > 2
        ):
            result = self.watch.poll(state, now)
            director = getattr(self.watch, "director", None)
            return director.poll(self.watch, state, now, result) if director else result
        return None


class Replay:
    """Read the existing observer only. Never open a capture or persist images."""

    def __init__(self, session):
        self.session = session
        self.frames = deque(maxlen=40)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.collect, daemon=True)
        self.thread.start()

    def collect(self):
        from codex_coach import PRIVATE, atomic_text
        from fast_scene import practice_state as read_state

        last = None
        while not self.stop.is_set():
            state = read_state()
            if not running(state, self.session):
                if (state.get("session") == self.session
                        and state.get("mode") == "practice" and state.get("receiving")
                        and not state.get("live") and not (state.get("coach") or {}).get("connected")):
                    with self.lock:
                        self.frames.clear()
                        last = None
                    continue
                return
            if eligible(state):
                scene = request_scene(state, PRIVATE, atomic_text, timeout=1.2)
                current = read_state()
                if fresh(scene, current):
                    with self.lock:
                        if last and (
                            current["events"] != last["events"]
                            or current["gaps"] != last["gaps"]
                            or current["sample"] < last["sample"]
                            or not self.frames or scene["stamp"] - self.frames[-1]["stamp"] > 1.5
                        ):
                            self.frames.clear()
                        last = current
                        scene.update(life=current["events"], gap=current["gaps"])
                        self.frames.append(scene)
            self.stop.wait(0.045)

    def snapshot(self):
        with self.lock:
            return list(self.frames)

    def close(self):
        self.stop.set()
        self.thread.join(2)
        self.frames.clear()


def review_message(state, frames, now):
    stills = history(frames, state, now)
    return {
        "question": "Review the last death. Give one specific decision to change next life.",
        "review": state["events"],
        "history": stills,
        "scene": None,
    }


def review_frames(message, state, now):
    if message.get("review") != state.get("events") or not state.get(
        "banner_confirmed"
    ):
        return []
    return history(message.get("history", []), state, now)


class AutoInbox:
    """Observe continuously. Only the audio owner consumes a still-useful cue."""

    def __init__(self, events):
        self.events = events
        self.lock = threading.Lock()
        self.pending = {}
        self.roast_only = lambda: True
        self.cached = None
        self.cached_turn = False
        self.serial = 0
        self.last_defense = -100.0
        self.reset_at = -1
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        from fast_scene import practice_state as read_state

        while not self.stop.wait(0.055):
            state = read_state()
            if (
                state.get("session") == self.events.session
                and state.get("mode") == "practice"
                and state.get("receiving") is True
                and not state.get("live")
                and not (state.get("coach") or {}).get("connected")
            ):
                with self.lock:
                    self.pending.clear()
                continue
            now = time.perf_counter()
            event = self.events.update(state, now)
            if event:
                self.offer(event, now)
                if event == "stop":
                    return

    def offer(self, event, now):
        with self.lock:
            if event == "match_reset":
                self.reset_at = now
                self.last_defense = -100.0
                self.pending.clear()
                self.wake.set()
                return
            if event in ("death", "again"):
                self.pending.clear()
                if self.roast_only():
                    event = "cached_" + event
            if event == "analysis":
                issue = str(getattr(self.events.watch, "issue", ""))
                if issue.startswith("objective:"):
                    event = "objective"
                elif issue.startswith("brief:{"):
                    event = "briefing"
            # Separate recorded map calls from fresh Luna analysis. One
            # should never replace the other while the speaker is busy.
            if event in ("analysis", "objective") and self.cached:
                if (str(getattr(self.events.watch, "issue", "")).startswith(
                        ("matchup:", "objective:", "defense:", "lane:", "laning:", "radar:", "lane-threat:"))
                        and self.cached(getattr(self.events.watch, "line", None))):
                    event = "cached_" + event
            if event in ("kill", "assist"):
                self.serial += 1
                event = (event, self.serial)
                awards = [k for k in self.pending if isinstance(k, tuple)]
                if len(awards) >= 16:
                    del self.pending[awards[0]]
            issue = getattr(self.events.watch, "issue", None)
            if event == "defense":
                # One slot per threatened structure, independent of cache hits.
                key = "defense|" + str(issue)
            else:
                key = event
            if key in self.pending:
                print("Replaced pending cue", event, "age_ms",
                      round((now-self.pending[key][0])*1000), flush=True)
            if event == "stop":
                self.pending.clear()
            if event == "danger":
                self.pending.pop("drop", None)
            self.pending[key] = (
                now,
                self.events.count,
                self.events.gaps,
                self.events.watch.stamp,
                getattr(self.events.watch, "line", None),
                getattr(self.events.watch, "issue", None) if isinstance(event, str) and event.removeprefix("cached_") in ("analysis", "defense", "objective", "briefing") else None,
            )
            self.wake.set()
            print("Auto detected", event[0] if isinstance(event, tuple) else event, flush=True)

    def wait(self, timeout):
        # One consumer. Events themselves remain in pending until selected.
        self.wake.wait(timeout)
        self.wake.clear()

    def critical(self, now):
        with self.lock:
            return any(
                k in self.pending and now - self.pending[k][0] < 3
                for k in ("danger", "stop")
            )

    def priority(self, now):
        with self.lock:
            return any(isinstance(k, str) and k.startswith("defense|") and now-v[0]<=8
                       for k,v in self.pending.items()) or any(k in self.pending and now - self.pending[k][0] <= ttl
                       for k, ttl in (("defense", 4), ("briefing", 9),
                                      ("objective", 12), ("analysis", 5)))

    def defense_valid(self, state, now):
        """Only renew from positive pressure on this exact objective."""
        age = now - self.stamp
        memory = getattr(self.events, "memory", None)
        parts = str(self.issue).split(":")
        if memory is not None and len(parts)==3 and parts[0]=="defense":
            from fast_walkers import snapshot
            t = (state.get("observation") or {}).get("clock")
            if type(t) is not int:
                return False
            with memory.lock:
                if memory.rollback is not None:
                    return False
                row = snapshot(memory.data,state,t,parts[2].lower()).get("our_"+parts[1])
            if row and row["status"] == "destroyed":
                return False
            if row and row["status"] in ("attacked","siege") and 0 <= t-row["clock"] <= 5:
                return True
        return age <= 8

    def update(self, state, now, generated_only=False, emergency_only=False, defense_only=False):
        with self.lock:
            defenses = [k for k in self.pending if isinstance(k,str) and k.startswith("defense|")]
            if now - self.last_defense < 4:
                defenses = []
            order = ["stop", "danger", "death", "again", *defenses, "briefing", "objective", "analysis"]
            if defense_only:
                order = ["stop", "danger", *defenses]
            elif emergency_only:
                order = ["stop", "danger"]
            elif not generated_only:
                order.extend(("cached_death", "cached_again"))
                order.extend(k for k in self.pending if isinstance(k, tuple))
                order.extend(("cached_objective", "cached_analysis", "drop", "recovered"))
            for key in order:
                if key not in self.pending:
                    continue
                event = "defense" if key in defenses else (key[0] if isinstance(key, tuple) else key.removeprefix("cached_"))
                self.cached_turn = isinstance(key, tuple) or key.startswith("cached_")
                stamp, self.count, self.gap, self.stamp, self.line, self.issue = self.pending[key]
                if event == "stop":
                    return event
                age = now - stamp
                hp = (state.get("observation") or {}).get("hp")
                ttl = {
                    "death": 8,
                    "again": 8,
                    "analysis": 5,
                    "briefing": 9,
                    "objective": 12,
                    "defense": 8,
                    "kill": 30,
                    "assist": 30,
                    "danger": 6,
                }.get(event, 3)
                if self.cached_turn and event in ("death", "again"):
                    ttl = 25
                if (
                    state["events"] != self.count
                    or state["gaps"] != self.gap
                    or (not self.defense_valid(state, now) if event == "defense" else age > ttl)
                ):
                    print("Expired cue", event, round(age, 2), flush=True)
                elif event in ("death", "again"):
                    if state.get("banner_confirmed"):
                        self.pending.pop(key)
                        return event
                elif not hp or not (eligible(state) or (
                    event in ("danger", "drop", "recovered") and health_only(state)
                )):
                    continue
                elif (
                    (event == "danger" and hp > 100)
                    or (event == "recovered" and hp < 200)
                    or (event == "drop" and hp <= 100)
                ):
                    print("Superseded cue", event, flush=True)
                elif hp <= 100 and event != "danger":
                    continue
                else:
                    self.pending.pop(key)
                    if event == "defense":
                        self.last_defense = now
                        print("Defense selected", self.issue, "wait_ms", round(age*1000), flush=True)
                    return "analysis" if event in ("objective", "briefing") else event
                self.pending.pop(key)
        return None

    def close(self):
        self.stop.set()
        self.thread.join(2)
