import io
import json
import threading
import unittest
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Box
from unittest.mock import Mock

import numpy as np

from fast_auto import AutoInbox, Events
from fast_objectives import select
from fast_parallel import Ahead
from fast_student import next_input
from test_codex_speech import isolated_runner
from test_fast_auto import state


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.detector = Events(state())
        self.detector.watch = Box(
            stamp=10, issue="defense:yellow:Walker", line="Yellow"
        )
        self.inbox = AutoInbox(self.detector)
        self.inbox.cached = lambda text: True
        self.mic = Box(next_turn=Mock(return_value=None), pending=[1], speaking=False)

    def test_questions_overlap_and_danger_wins(self):
        runner = isolated_runner()
        runner.now = Mock(return_value=10)
        entered, release = threading.Event(), threading.Event()

        def respond():
            entered.set()
            if not release.wait(4):
                raise TimeoutError()
            return json.dumps("Answer")

        worker = Box(stdin=io.StringIO(), stdout=Box(readline=respond))
        live = state()
        memory = Box(context=lambda *_: {"match_epoch": "abc"})
        with TemporaryDirectory() as folder:
            ahead = Ahead(
                worker,
                lambda: live,
                memory,
                Box(snapshot=list),
                self.inbox,
                Path(folder) / "stop",
                "test",
            )
            try:
                first, second = Future(), Future()
                mic = runner.TurnQueue(Mock(side_effect=[first, second]))
                mic.continuous = True
                mic.ahead = ahead
                audio = np.ones(8000)
                mic.enqueue(audio)
                first.set_result("What should I buy?")
                self.assertTrue(entered.wait(2))
                job = mic.plan[1]
                mic.enqueue(audio.copy())
                second.set_result("Where should I go?")
                runner.now.return_value = 11
                self.inbox.offer("defense", 10)
                self.inbox.offer("danger", 10)
                self.assertEqual(
                    next_input(self.inbox, mic, state(hp=70), 11), "danger"
                )
                self.assertEqual(next_input(self.inbox, mic, live, 12), "defense")
                self.assertFalse(job.done())
                release.set()
                job.result(2)
                self.assertIs(mic.next_turn(), audio)
                q = mic.transcript(None, audio)
                self.assertEqual(
                    ahead.reuse(mic.claimed_plan, q, "direct")[1], "Answer"
                )
                mic.plan[1].result(2)
                self.assertEqual(len(worker.stdin.getvalue().splitlines()), 2)
                live["session"] = "another"
                self.assertIsNone(ahead.reuse(job, q, "direct"))
                live["session"] = "test"
                memory.context = lambda *_: {"match_epoch": "other"}
                self.assertIsNone(ahead.reuse(job, q, "direct"))
                memory.context = lambda *_: {"match_epoch": "abc"}
                live["events"] += 1
                self.assertIsNone(ahead.reuse(job, q, "direct"))
                self.assertIsNone(ahead.submit("Metro stop", 12))
            finally:
                release.set()
                ahead.close()

    def test_prepared_answer_grace_without_stale_visual_or_damage(self):
        from unittest.mock import patch

        live = state()
        memory = Box(context=lambda *_: {"match_epoch": "abc"})
        ahead = Ahead(None, lambda: live, memory, None, self.inbox, None, "test")
        self.addCleanup(ahead.close)
        msg = {
            "question": "Where",
            "student_intent": "direct",
            "match_memory": memory.context(),
            "scene": None,
        }
        job = Future()
        job.set_result((100, 101, 0, 0, 800, msg, "Answer"))

        def reuse(age):
            with (
                patch("fast_parallel.perf_counter", return_value=100 + age),
                patch("fast_parallel.monotonic", return_value=100 + age),
            ):
                return ahead.reuse(job, "Where", "direct")

        self.assertIsNotNone(reuse(9.9))
        self.assertIsNone(reuse(10.1))
        msg["scene"] = {"stamp": 100}
        self.assertIsNotNone(reuse(3.9))
        self.assertIsNone(reuse(4.1))
        live["observation"]["hp"] = 690
        self.assertIsNone(reuse(3.9))

    def test_separate_defenses_and_replacement(self):
        self.inbox.offer("defense", 10)
        self.detector.watch.line = "Renewed"
        self.inbox.offer("defense", 11)
        self.detector.watch.issue = "defense:green:Guardian"
        self.detector.watch.line = "Green"
        self.inbox.offer("defense", 12)
        for t, line in [(13, "Renewed"), (17, "Green")]:
            self.assertEqual(next_input(self.inbox, self.mic, state(), t), "defense")
            self.assertEqual(self.inbox.line, line)
        self.assertFalse(self.inbox.pending)

    def test_expired_defense_requires_refresh(self):
        row = {
            "confirmed": True,
            "clock": 299,
            "life": 0,
            "gap": 0,
            "status": "attacked",
        }
        self.detector.memory = Box(
            lock=threading.RLock(), rollback=None, data={"walkers": {"our_yellow": row}}
        )
        self.inbox.offer("defense", 10)
        self.assertEqual(self.inbox.update(state(), 30.64), "defense")
        row["clock"] = 290
        self.inbox.offer("defense", 10)
        self.assertIsNone(self.inbox.update(state(), 30.64))
        row.update(clock=300, status="destroyed")
        self.inbox.offer("defense", 10)
        self.assertIsNone(self.inbox.update(state(), 11))

    def test_cards(self):
        self.assertEqual(select("turn around", {}), {})
        self.assertEqual(
            set(select("urn, mid boss, sinners, bridge buff, guardian", {})),
            {"urn", "rejuvenator", "sinners", "bridge", "lane_structures"},
        )
        self.assertIn(
            "lane_structures",
            select("", {"walker_status": {"our_blue": {"status": "siege"}}}),
        )
