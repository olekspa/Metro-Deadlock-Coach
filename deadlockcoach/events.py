"""Local decision gate for unsolicited cues. No network or model polling."""

from .match import Memory, swing
from .personality import live_line
from .tactics import BUILD, brief, opportunity, wave_tip


class MapCalls:
    """Integrated coach. Verified scene decisions, plus one critical warning."""

    def __init__(self):
        self.memory = Memory()
        self.last_call = self.danger = -100
        self.armed = True
        self.last_sample = None
        self.emergencies = 0
        self.last_death = None
        self.called = {}
        self.death_call = None
        self.lesson_count = 0
        self.pending_shift = None
        self.shift_since = -100

    def suggest(self, info, analyst, scenes, now, last_audio):
        from .awareness import live_opportunity

        if (
            analyst.outcome
            or analyst.view_status
            or analyst.view_answer
            or now - analyst.last_in < 4
            or now - last_audio < 3
        ):
            return None
        lesson = live_opportunity(info, analyst, scenes, now)
        # A banner or timer change can arrive one tick before voice activity.
        # Give the player first refusal on the event before opening a second turn.
        shift = (
            (lesson, info.get("events") if lesson == "death" else None)
            if lesson in ("death", "outnumbered", "advantage", "lost", "won")
            else None
        )
        if shift != self.pending_shift:
            self.pending_shift = shift
            self.shift_since = now
        if shift and now - self.shift_since < 1.25:
            return None
        if not lesson or now - self.called.get(lesson, -100) < 60:
            return None
        if lesson == "death" and info.get("events") == self.death_call:
            return None
        opening = (
            not self.lesson_count
            and analyst.last_view_source == "opening"
            and lesson
            in (
                "lane_entry",
                "leaving_base",
                "crossfire_risk",
                "exposed",
                "wave_near_structure",
            )
        )
        if not opening and now - self.last_call < (8 if lesson == "death" else 35):
            return None
        self.called[lesson] = self.last_call = now
        self.lesson_count += 1
        if lesson == "death":
            self.death_call = info.get("events")
        return lesson

    def answered(self, info, now):
        """A response already coached this situation. Do not queue a second lecture."""
        self.last_call = now
        if info.get("banner_confirmed") and (info.get("observation") or {}).get(
            "respawn_banner"
        ):
            self.death_call = info.get("events")

    def critical(self, info, now):
        row = info.get("observation") or {}
        if not info.get("live") or self.last_sample == info.get("sample"):
            return False
        self.last_sample = info["sample"]
        if row.get("respawn_banner") and info.get("banner_confirmed"):
            self.armed = True
            if info.get("events") != self.last_death and row.get("clock") is not None:
                self.memory.remember(row["clock"], "death")
                self.last_death = info.get("events")
        hp = row.get("hp")
        if type(hp) is not int or hp <= 0 or row.get("respawn_banner") is not False:
            return False
        if hp >= 200:
            self.armed = True
        if hp > 100 or not self.armed or now - self.danger < 35:
            return False
        self.armed = False
        self.last_call = self.danger = now
        self.emergencies += 1
        if row.get("clock") is not None:
            self.memory.remember(row["clock"], "danger")
        return True

    def can_suggest(self, now, last_input, last_audio):
        return (
            now - self.last_call >= 35
            and now - last_input >= 8
            and now - last_audio >= 6
        )


class Events:
    def __init__(self):
        self.memory = Memory()
        self.last_clock = None
        self.seen = set()
        self.last_call = -100
        self.danger = -100
        self.last_sample = None

    def visual(self, key, t, tone, line):
        previous = self.memory.recent_kill
        self.memory.remember(t, key)
        if tone == "rage":
            if key == "kill" and 0 < t - previous <= 20:
                return "Another kill?! Okay, now convert it. Where’s the nearest objective with a wave?"
            if (
                key in ("push_walker", "guardian", "push_base")
                and 0 < t - previous <= 20
            ):
                return "There’s the payoff for that kill! Pressure the objective with your wave. Watch the flank."
        return line

    def step(self, info, tone, catalog, now, *, busy=False):
        row = info.get("observation") or {}
        t, hp = row.get("clock"), row.get("hp")
        if not info.get("live") or t is None or self.last_sample == info.get("sample"):
            return
        self.last_sample = info["sample"]
        previous = self.last_clock
        self.last_clock = t
        if previous is None or not 0 <= t - previous <= 3:
            return
        dead = row.get("respawn_banner")
        death = ("death", info.get("events"))
        confirmed = dead and info.get("banner_confirmed")
        if confirmed and death not in self.seen:
            self.seen.add(death)
            self.memory.remember(t, "death")
        if dead and busy:
            return
        if dead and now - self.last_call >= 5:
            team = self.memory.team(row, tone, now)
            if team:
                self.seen.add(("review", info.get("events")))
                self.last_call = now
                return team
        if dead:
            review = ("review", info.get("events"))
            if confirmed and review not in self.seen and now - self.last_call >= 5:
                self.seen.add(review)
                self.last_call = now
                if tone == "rage" and self.memory.deaths >= 2:
                    return f"Death number {self.memory.deaths} since I joined. The respawn screen’s getting a little too familiar. What was the exit?"
                if (
                    tone == "rage"
                    and len((info.get("last_respawn") or {}).get("samples", [])) < 2
                ):
                    return "There’s the respawn screen. While we’re here, count who’s alive before you run straight back in."
                return live_line(info, tone)
            return
        if hp is None or hp <= 0 or row.get("respawn_banner") is not False:
            return
        old = (info.get("recent_hp") or {}).get("hp")
        if hp <= 100 or (old and hp <= old * 0.55 and old - hp >= 100):
            if now - self.danger >= 20:
                self.danger = self.last_call = now
                self.memory.remember(t, "danger")
                if busy:
                    return f"Break sight now! {hp} HP. Heal behind cover."
                return (
                    live_line(info, tone)
                    if tone == "rage"
                    else f"Get to cover. {hp} HP."
                )
            return
        if busy or now - self.danger < 12:
            return
        if now - self.last_call >= 5:
            team = self.memory.team(row, tone, now)
            if team:
                self.last_call = now
                return team
        if swing(row) or t < self.memory.pressure_until:
            return
        if (
            catalog.get("usable")
            and catalog.get("version") == BUILD
            and 8 <= t <= 22
            and "wave" not in self.seen
            and now - self.last_call >= 10
        ):
            self.seen.add("wave")
            self.memory.remember(t, "opening_wave")
            self.last_call = now
            return wave_tip(t, tone)
        event = opportunity(t)
        if not event or not catalog.get("usable") or catalog.get("version") != BUILD:
            return
        if event[0] in self.seen or now - self.last_call < 12:
            return
        self.seen.add(event[0])
        self.last_call = now
        self.memory.remember(t, "timer_" + str(event[0]))
        return brief(info, tone, catalog)
