"""Offline checks for unsolicited coaching. No devices or inference."""

import unittest

from fast_auto import Events, history, review_frames
from fast_tactics import Schedule, callout
from fast_watch import validated


class TestReactions(unittest.TestCase):
    def test_visual_question(self):
        from fast_scene import visual_question

        for text in ("Can you hear me?", "Why aren't you replying?", "Tell me a joke"):
            self.assertFalse(visual_question(text))
        for text in ("Look at my lane", "Should I push?", "Where is the wave?"):
            self.assertTrue(visual_question(text))

    def test_inbox(self):
        from types import SimpleNamespace

        from fast_auto import AutoInbox

        e = Events(state())
        e.watch = SimpleNamespace(stamp=0)
        inbox = AutoInbox(e)
        inbox.offer("danger", 1)
        self.assertEqual(inbox.update(state(4, 60), 1.5), "danger")
        self.assertIsNone(inbox.update(state(5, 60), 1.6))
        inbox.offer("danger", 2)
        self.assertIsNone(inbox.update(state(6, 300), 2.2))
        inbox.offer("analysis", 3)
        self.assertIsNone(inbox.update(state(7), 12))
        inbox.offer("analysis", 8)
        self.assertIsNone(inbox.update(state(8, events=1), 8.1))

    def test_quiet_lane(self):
        from fast_tactics import Watch

        w = Watch.__new__(Watch)
        w.since = w.pending = None
        from unittest.mock import Mock

        from fast_tactics import WakeGate

        w.gate = WakeGate()
        w.replay = Mock()
        w.replay.snapshot.return_value = []
        w.sent = 0
        w.last = -100
        w.enabled = False
        w.schedule = Schedule()
        self.assertIsNone(w.poll(state(), 1))
        self.assertIsNone(w.poll(state(), 24))
        self.assertIsNone(w.poll(state(), 25))
        self.assertIsNone(w.poll(state(), 26))
        self.assertIsNone(w.poll(state(events=1), 36))

    def test_visual_sequence(self):
        import time

        from fast_tactics import sequence

        now = time.monotonic()
        frames = [
            {
                "session": "test",
                "life": 0,
                "gap": 0,
                "clock": 300 - d,
                "hp": 800,
                "stamp": now - d,
            }
            for d in (6, 3, 0)
        ]
        self.assertEqual(sequence(frames, state(), now), frames)
        for key, value in (
            ("session", "old"),
            ("life", 1),
            ("gap", 1),
            ("stamp", now - 20),
        ):
            self.assertFalse(
                sequence([{**frames[0], key: value}, *frames[1:]], state(), now)
            )

    def test_decision_evidence(self):
        from fast_watch import advice

        frames = [{"clock": 296, "hp": 950}, {"clock": 300, "hp": 800}]
        result = dict(
            cue="coach",
            topic="position",
            before="beside ally",
            after="past cover",
            change="worsening",
            line="You left cover alone. Push with your ally.",
            **frames[-1],
        )
        self.assertEqual(advice(result, frames)["line"], result["line"])
        for field, value in (
            ("change", "recovering"),
            ("change", "unchanged"),
            ("change", "uncertain"),
            ("after", "beside ally"),
            ("hp", 790),
            ("clock", 299),
            ("line", ""),
        ):
            self.assertIsNone(advice({**result, field: value}, frames))

    def test_static_scene(self):
        from fast_watch import changed
        from verify_decisions import frame

        for kind in ("quiet", "hud", "advance", "retreat"):
            self.assertEqual(
                changed([frame(i, kind) for i in range(3)]),
                kind in ("advance", "retreat"),
            )

    def test_priority(self):
        from types import SimpleNamespace

        from fast_auto import AutoInbox

        e = Events(state())
        e.watch = SimpleNamespace(stamp=0)
        box = AutoInbox(e)
        box.offer("drop", 1)
        box.offer("danger", 1.5)
        box.offer("analysis", 2)
        self.assertTrue(box.critical(2.1))
        self.assertEqual(box.update(state(12, 60), 5.5), "danger")
        self.assertIsNone(box.update(state(13, 60), 5.6))
        box.offer("kill", 5.7)
        self.assertEqual(box.update(state(14), 5.8), "analysis")
        self.assertEqual(box.update(state(15), 5.9), "kill")
        self.assertIsNone(box.update(state(16), 6))

    def test_critical_after_damage(self):
        e = Events(state())
        e.update(state(1, 510), 1)
        self.assertEqual(e.update(state(2, 500, recent_hp={"hp": 800}), 1.2), "drop")
        e.update(state(3, 90), 1.4)
        self.assertEqual(e.update(state(4, 70), 1.6), "danger")

    def test_intensity(self):
        import tempfile

        import numpy as np

        from fast_auto import ReactionCache

        levels = {}

        def render(packet):
            levels[packet["text"]] = packet["level"]
            yield np.ones(5)

        with tempfile.TemporaryDirectory() as folder:
            cache = ReactionCache(render, folder)
            for event, level in [
                ("danger", 5),
                ("drop", 3),
                ("again", 4),
                ("kill", 2),
                ("assist", 2),
                ("death", 2),
            ]:
                text, _ = cache.take(event)
                self.assertEqual(levels[text], level)

    def test_changed_feed_row(self):
        import numpy as np

        from fast_feed import FeedEdge

        edge = FeedEdge()
        row = np.zeros((98, 470, 3), dtype=np.uint8)
        self.assertFalse(edge.ready(row, 1))
        self.assertTrue(edge.ready(row, 1.2))
        self.assertFalse(edge.ready(row, 1.4))
        row[:, 210:360] = 240
        self.assertFalse(edge.ready(row, 1.6))
        self.assertTrue(edge.ready(row, 1.8))

    def test_rotation(self):
        import tempfile

        from fast_reactions import BANK, Deck

        with tempfile.TemporaryDirectory() as folder:
            for event, lines in BANK.items():
                turns = [Deck(folder).take(event) for _ in range(len(lines) + 1)]
                self.assertEqual(set(turns[:-1]), set(lines))
                self.assertNotEqual(turns[-1], turns[-2])

    def test_credit(self):
        from fast_feed import Feed

        f = Feed("TestPilot")
        row = {"hero_kill": True, "killer": "TestPilot", "victim": "Bot", "assist_tags": []}
        self.assertEqual(f.accept(row, 1), "kill")
        self.assertIsNone(f.accept(row, 5))
        for edit in (
            {"killer": "TestPilot2"},
            {"hero_kill": False},
            {"killer": "Bot", "victim": "TestPilot"},
            {"assist_tags": ["TestPilot"]},
        ):
            self.assertIsNone(f.accept({**row, **edit}, 25))
        self.assertEqual(
            f.accept({**row, "killer": "Ally", "assist_tags": ["TestPilot"]}, 26), "assist"
        )

    def test_second_row_and_repeated_feed(self):
        from fast_feed import Feed
        feed = Feed("TestPilot")
        row = dict(hero_kill=True, killer="Other", victim="Bot", assist_tags=[])
        packet = {"rows": [row, dict(row, killer="TestPilot", victim="Another")]}
        self.assertEqual(feed.accept(packet, 1), "kill")
        self.assertIsNone(feed.accept(packet, 3))
        self.assertIsNone(feed.accept({"rows": []}, 6))

    def test_banter_spacing(self):
        from test_codex_speech import isolated_runner
        ready = isolated_runner().banter_ready
        self.assertTrue(ready(state(), 10, 85, False))
        self.assertFalse(ready(state(), 10, 84, False))
        self.assertFalse(ready(state(), 10, 85, True))
        self.assertFalse(ready(state(hp=80), 10, 85, False))
        self.assertFalse(ready(state(banner=True), 10, 85, False))


def state(i=0, hp=800, clock=300, events=0, banner=False, **kw):
    return {
        "mode": "practice",
        "live": True,
        "session": "test",
        "events": events,
        "sample": i,
        "gaps": 0,
        "observation": {"clock": clock, "hp": hp, "respawn_banner": banner},
        "banner_confirmed": banner,
        **kw,
    }


class Automatic(unittest.TestCase):
    def setUp(self):
        self.e = Events(state())

    def test_two_distinct_samples(self):
        self.assertIsNone(self.e.update(state(1, 80), 1))
        self.assertIsNone(self.e.update(state(1, 80), 1.1))
        self.assertEqual(self.e.update(state(2, 80), 1.2), "danger")
        self.assertIsNone(self.e.update(state(3, 80), 3))
        self.assertIsNone(self.e.update(state(4, 400), 6))
        self.assertEqual(self.e.update(state(5, 400), 7), "recovered")
        self.assertIsNone(self.e.update(state(6, 70), 8))
        self.assertIsNone(self.e.update(state(7, 70), 9))

    def test_gap(self):
        self.e.update(state(1, 50), 1)
        self.assertIsNone(self.e.update(state(3, 90), 2))
        self.assertIsNone(self.e.update(state(4, None), 3))
        self.assertIsNone(self.e.update(state(5, 0), 4))
        self.assertIsNone(self.e.update(state(6, 100), 5))

    def test_drop(self):
        self.e.update(state(1, 320), 1)
        self.assertEqual(self.e.update(state(2, 310, recent_hp={"hp": 800}), 2), "drop")
        self.assertIsNone(self.e.update(state(3, 280, recent_hp={"hp": 800}), 3))

        self.assertIsNone(self.e.update(state(4, 260, recent_hp={"hp": 800}), 22))
        self.e.update(state(5, 90), 23)
        self.assertEqual(self.e.update(state(6, 85), 24), "danger")

    def test_damage_verdicts(self):
        from fast_reactions import BANK, death_followup
        for line in ("The trade paid nothing.", "Garbage trade, bro.",
                     "You lost health for nothing.", "That trade's garbage."):
            self.assertIsNone(death_followup("2|" + line, "", []))
        self.assertFalse(any("trade" in line for line in BANK["drop"]))
        tip = "2|Next time, peek from the wall."
        self.assertEqual(death_followup(tip, "", []), tip)

    def test_death_latch(self):
        self.assertIsNone(self.e.update(state(1, None, banner=True), 1))
        self.assertEqual(
            self.e.update(state(2, None, events=1, banner=True), 2), "death"
        )
        self.assertIsNone(self.e.update(state(3, None, events=1, banner=True), 3))
        self.assertEqual(
            self.e.update(state(4, None, events=2, banner=True), 30), "again"
        )

    def test_stop(self):
        for changes in (
            {"live": False},
            {"session": "other"},
            {"coach": {"connected": True}},
            {"mode": "demo"},
        ):
            self.assertEqual(self.e.update({**state(1), **changes}, 1), "stop")

    def test_replay(self):
        s = state(
            55,
            None,
            events=1,
            banner=True,
            last_respawn={"status": "observed", "first_banner_clock": 300},
        )
        f = [
            {"stamp": i, "clock": i, "life": 0, "gap": 0, "session": "test"}
            for i in range(288, 302)
        ]
        self.assertEqual([a["clock"] for a in history(f, s, 300)], [292, 297, 300])
        for bad in [{"life": 1}, {"gap": 2}, {"session": "wrong"}]:
            self.assertFalse(history([{**a, **bad} for a in f], s, 300))
        self.assertFalse(history(f, s, 310))
        self.assertFalse(review_frames({"review": 2, "history": f}, s, 300))
        self.assertFalse(history(f, {**s, "banner_confirmed": False}, 300))

    def test_clock_events(self):
        schedule = Schedule()
        for t, name in [
            (10, "opening"),
            (105, "Small camps"),
            (165, "Surface boxes"),
            (285, "Bridge buffs"),
            (465, "Sinner’s Sacrifice"),
            (584, "Bridge buffs"),
        ]:
            self.assertEqual(schedule.check(state(clock=t), t, True), name)
            self.assertIsNone(schedule.check(state(clock=t), t + 1, True))

    def test_cadence(self):
        s = Schedule()
        for t, cue in [(54, "creeps"), (1219, "rotate"), (2114, "lane")]:
            self.assertEqual(s.check(state(clock=t), t, True), cue)

    def test_suppress(self):
        s = Schedule()
        self.assertIsNone(s.check(state(clock=165), 10, False))
        self.assertIsNone(s.check(state(clock=165, hp=60), 10, True))
        self.assertIsNone(s.check(state(clock=165, banner=True), 10, True))

    def test_evidence(self):
        scene = {"hp": 400, "clock": 321}
        data = {**scene, "cue": "gank", "evidence": "enemies_converging_two_angles"}
        self.assertEqual(validated(data, scene), "gank")
        for change in [
            {"clock": 320},
            {"hp": 410},
            {"evidence": "unknown"},
            {"cue": "guardian"},
        ]:
            self.assertEqual(validated({**data, **change}, scene), "skip")

    def test_varies(self):
        seen = {}
        self.assertEqual(len({callout("Bridge buffs", seen) for _ in range(3)}), 3)

class CoachStartupTests(unittest.TestCase):
    def test_intro_across_sessions(self):
        import tempfile
        from fast_reactions import Greeting, BANK, speech_text
        from fast_memory import MatchMemory

        with tempfile.TemporaryDirectory() as folder:
            memory = MatchMemory(folder, state(clock=20))
            gate = Greeting(folder)
            self.assertTrue(gate.claim(memory, 1000))
            self.assertFalse(gate.claim(memory, 1010))
            self.assertFalse(Greeting(folder).claim(memory, 1020))
            memory.reset()
            memory.observe(state(clock=45))
            self.assertFalse(Greeting(folder).claim(memory, 1025))
            memory.reset()
            memory.observe(state(clock=365))
            self.assertFalse(gate.claim(memory, 1345))
            memory.reset()
            memory.observe(state(clock=10))
            self.assertTrue(gate.claim(memory, 1800))
        all_lines = [line for lines in BANK.values() for line in lines]
        self.assertEqual(len(set(all_lines)), len(all_lines))
        for line in all_lines:
            self.assertEqual(speech_text(line), line)
        self.assertEqual(speech_text("Shiv, Coach Metro here. Hold green."), "Shiv, Hold green.")
        self.assertEqual(speech_text("I\u2019m Coach Metro. The bots left."), "The opponents left.")
        self.assertEqual(speech_text("Coach Metro here."), "")
        self.assertEqual(speech_text("That bot left."), "That opponent left.")

    def test_partial_health_only(self):
        from unittest.mock import Mock
        from fast_auto import AutoInbox
        e = Events(state())
        e.watch = Mock(stamp=0)
        inbox = AutoInbox(e)
        for i in [1, 2]:
            row = state(i, 70, clock=None, banner=None)
            row["observation"]["status"] = "partial"
            result = e.update(row, i)
        self.assertEqual(result, "danger")
        inbox.offer(result, 2)
        self.assertEqual(inbox.update(row, 2.1), "danger")
        e.watch.poll.assert_not_called()
