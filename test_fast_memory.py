"""Offline synthetic practice tests. No device or subscription calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import Mock

from fast_memory import MatchMemory, map_evidence
from fast_auto import Events
from fast_watch import review_input


def state(t, life=0, gap=0, session="match", dead=False):
    return dict(session=session, live=True, mode="practice", sample=100+t, events=life,
                gaps=gap, banner_confirmed=dead, observation=dict(clock=t,
                hp=None if dead else 540, souls=180, respawn_banner=dead))


def frame(t):
    return dict(session="match", clock=t, hp=540, map_panel=True, life=0,
                gap=0, stamp=t, jpeg="fixture-not-for-disk")


class HeroIdentity(unittest.TestCase):
    def test_rotation_requires_two_positive_sightings(self):
        from fast_tactics import map_change_tip
        own = marker("", "middle-left", "self")
        prior = dict(clock=15, life=0, gap=0, seen=[own, marker(zone="middle-center")])
        self.assertEqual(map_change_tip([own, marker()], prior, frame(23))[0], "enemy arrival")
        self.assertIsNone(map_change_tip([own], prior, frame(23)))
        self.assertIsNone(map_change_tip([own, marker()], prior, frame(60)))
        self.assertIsNone(map_change_tip([own, marker()], prior, dict(frame(23), gap=1)))

    def test_objective_once_without_luna(self):
        from fast_tactics import Watch, Schedule
        w = Watch.__new__(Watch)
        w.last, w.sent, w.pending, w.enabled = -100, 90, None, True
        w.schedule, w.counts = Schedule(), {}
        self.assertEqual(w.poll(state(585), 100), "analysis")
        self.assertEqual(w.issue, "objective:Bridge buffs")
        self.assertIsNone(w.poll(state(586), 101))
        self.assertIsNone(w.poll(state(615), 130))

    def test_match_scoped_identity(self):
        from fast_scene import identity_question, visual_question
        from fast_feed import Feed
        with TemporaryDirectory() as folder:
            memory = MatchMemory(folder, state(20))
            for t in (15, 19):
                memory.review(frame(t), dict(sightings=[], controlled_hero="Infernus"))
                if t == 15:
                    self.assertIsNone(memory.context(state(20))["controlled_hero"])
            hero = MatchMemory(folder, state(22, 1)).context(state(22, 1))["controlled_hero"]
            self.assertEqual(hero, "Infernus")
            self.assertIsNone(MatchMemory(folder, state(22, session="other")).context(
                state(22, session="other"))["controlled_hero"])
            feed = Feed("TestPilot")
            row = dict(hero_kill=True, killer="INFERNUS", victim="SEVEN", assist_tags=[])
            self.assertEqual(feed.accept(row, 10, hero), "kill")
            self.assertIsNone(feed.accept(dict(row, killer="TestPilot"), 11, hero))
            self.assertIsNone(feed.accept(dict(row, killer="VISCous"), 12, hero))
            self.assertIsNone(feed.accept(dict(row, victim="TestPilot"), 13, hero))
            self.assertEqual(feed.accept(dict(row, killer="Dynamo", assist_tags=["Infernus"]), 14, hero), "assist")
            memory.review(frame(20), dict(sightings=[], controlled_hero="Seven"))
            self.assertEqual(memory.context(state(20))["controlled_hero"], hero)
            memory.observe(state(25))
            memory.review(frame(25), dict(sightings=[], controlled_hero="Seven"))
            self.assertIsNone(memory.context(state(25))["controlled_hero"])
        for q in ("What hero am I playing?", "Who am I playing as?", "Which character am I on?"):
            self.assertTrue(identity_question(q))
            self.assertTrue(visual_question(q))
        self.assertFalse(identity_question("Who am I playing against?"))


def marker(name="Mirage", zone="middle-left", team="enemy"):
    return dict(hero=name, zone=zone, team=team, clear=True)


def result(t, seen):
    return dict(sightings=seen, cue="coach", clock=t, hp=540, issue="repeek",
                change="worsening", before="behind wall", after="second peek",
                line="DRAFT must never enter playback history")


class HistoryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.m = MatchMemory(self.folder, state(100))

    def review(self, t, markers):
        self.m.observe(state(t))
        data = result(t, markers)
        data["sightings"] = map_evidence(data, frame(t), {"Mirage", "Ivy"})
        self.m.review(frame(t), data)

    def test_last_seen_and_death(self):
        self.review(101, [marker(), marker("Ivy","bottom-left","ally"),marker("","top-left","self")])
        self.review(108, [marker(zone="top-center")])
        e = Events(state(108))
        e.memory = self.m
        self.assertEqual(e.update(state(110,1,dead=True),110), "death")
        c = self.m.context(state(112,1,dead=True))
        self.assertEqual(c["last_pre_death_map"]["clock"],108)
        self.assertEqual(c["recent_events"][-1]["kind"],"death")
        self.assertEqual(len(c["last_seen"]),3)
        self.assertTrue(all(item["prior_life"] for item in c["last_seen"]))
        self.assertEqual(c["last_seen"][0]["age_s"],4)
        self.assertEqual(c["last_seen"][0]["previous"]["zone"],"middle-left")
        self.assertNotIn("fixture-not-for-disk", self.m.path.read_text())

    def test_no_guesses(self):
        data = result(100,[marker(),marker(),marker("bogus"),dict(marker("Ivy"),clear=False)])
        self.assertEqual(map_evidence(data,frame(100),{"Mirage","Ivy"}),[])
        self.assertIsNone(map_evidence(data,frame(101),{"Mirage"}))
        self.assertIsNone(map_evidence(dict(data,hp=100),frame(100),{"Mirage"}))
        self.m.review(dict(frame(100),gap=1),data)
        self.m.review(dict(frame(100),life=1),data)
        self.m.review(frame(80),data)
        self.assertFalse(self.m.data["maps"])

    def test_separate_observation_and_audio(self):
        self.review(100,[])
        self.review(106,[])
        self.assertFalse(self.m.context(state(106))["completed_audio"])
        self.m.played("analysis","Drop behind the wall.",107,"repeek")
        for i in range(8):
            self.m.played("answer", "Next wave.", 109+i)
        self.review(126,[])
        self.m.close()
        again = MatchMemory(self.folder,state(127))
        c = again.context(state(127))
        self.assertEqual(c["issue_counts"], {"repeek":2})
        self.assertIn("Drop behind the wall.", str(c["completed_audio"]))
        self.assertNotIn("DRAFT",str(c))
        self.assertIn("Drop behind the wall.",str(review_input([dict(frame(127),match_memory=c)])))
        self.assertFalse(again.context(state(127,session="other")))
        self.assertFalse(MatchMemory(self.folder,state(127,session="other")).data["audio"])

    def test_clock_restart(self):
        self.review(110,[marker()])
        self.m.observe(state(0))
        self.assertEqual(self.m.context(state(0)),{})
        self.m.observe(state(111))
        self.assertTrue(self.m.context(state(111))["last_seen"])
        self.m.observe(state(2))
        self.m.observe(state(3))
        self.assertFalse(self.m.context(state(3))["last_seen"])

    def test_silent_map_update(self):
        self.m.review(frame(100),dict(sightings=[marker()],cue="skip"))
        context = self.m.context(state(105))
        self.assertEqual(context["last_seen"][0]["age_s"],5)
        self.assertFalse(context["visual_assessments"])
        self.assertFalse(context["completed_audio"])

    def test_visual_worker_and_audio_are_separate(self):
        from concurrent.futures import Future
        from fast_tactics import Watch
        from fast_auto import AutoInbox
        w = Watch.__new__(Watch)
        w.memory = self.m
        w.pending = Future()
        w.frame = frame(100)
        w.cooldown = {}
        w.last = -100
        w.sent = 90
        review = result(100, [])
        review.update(topic="corner", issue="repeek")
        w.pending.set_result(review)
        self.assertEqual(w.poll(state(100),101), "analysis")
        e = Events(state(100))
        e.watch = w
        inbox = AutoInbox(e)
        inbox.offer("analysis",101)
        self.assertEqual(inbox.update(state(100),102),"analysis")
        self.assertEqual(inbox.issue,"repeek")
        self.assertEqual(self.m.context(state(100))["completed_audio"],[])
        self.assertEqual(self.m.context(state(100))["issue_counts"],{"repeek":1})

    def test_underflow_and_interruption(self):
        import numpy as np
        from test_codex_speech import isolated_runner
        runner = isolated_runner()
        events = Mock()
        events.critical.return_value = False
        faults = set()
        device = Mock()
        device.write.return_value = True
        self.assertTrue(runner.write_interruptible(device, np.zeros(3000), events, faults))
        self.assertIn("underflow", faults)
        events.critical.return_value = True
        self.assertFalse(runner.write_interruptible(device, np.zeros(3000), events, set()))

    def test_bounded_storage(self):
        for i in range(400):
            self.m.append("events",dict(clock=i,kind="assist"))
        self.m.close()
        self.assertEqual(len(json.loads(self.m.path.read_text())["events"]),256)
