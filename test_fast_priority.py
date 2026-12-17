import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

from fast_auto import AutoInbox, Events
from fast_light import Output
from fast_student import next_input
from test_fast_auto import state


class PlaybackPriority(unittest.TestCase):
    def setUp(self):
        detector = Events(state())
        detector.watch = SimpleNamespace(stamp=10, issue="radar:deep:blue", line="Cached map")
        self.q = AutoInbox(detector)
        self.q.cached = lambda text: text == "Cached map"
        self.mic = SimpleNamespace(next_turn=Mock(return_value=None), pending=[])

    def test_mic_then_fresh_coaching_then_all_awards_then_recorded_map(self):
        q = self.q
        for event in ("kill", "assist", "kill", "analysis"):
            q.offer(event, 10)
        q.events.watch.line = "Fresh"
        q.offer("analysis", 11)
        self.mic.next_turn.side_effect = [b"question", None, None, None, None, None]
        self.assertEqual(next_input(q, self.mic, state(), 12), b"question")
        self.assertEqual(next_input(q, self.mic, state(), 12), "analysis")
        self.assertEqual(q.line, "Fresh")
        self.assertEqual([next_input(q, self.mic, state(), 13) for _ in range(4)],
                         ["kill", "assist", "kill", "analysis"])
        self.assertEqual(q.line, "Cached map")

    def test_pending_mic_precedes_routine_luna_but_danger_still_wins(self):
        self.q.events.watch.line = "Generated observation"
        self.q.offer("analysis", 1)
        self.mic.pending = [object()]
        self.mic.next_turn.return_value = b"question"
        self.q.offer("danger", 2)
        self.assertEqual(next_input(self.q, self.mic, state(hp=50), 2), "danger")
        self.assertEqual(next_input(self.q, self.mic, state(), 3), b"question")
        self.mic.pending.clear()
        self.mic.next_turn.return_value = None
        self.assertEqual(next_input(self.q, self.mic, state(), 4), "analysis")

    def test_decoding_holds_kill_but_not_low_hp(self):
        q = self.q
        self.mic.pending = [object()]
        q.offer("kill", 1)
        self.assertIsNone(next_input(q, self.mic, state(), 2))
        q.offer("danger", 3)
        self.assertTrue(q.critical(3.1))
        self.assertEqual(next_input(q, self.mic, state(hp=60), 3.1), "danger")
        self.mic.pending.clear()
        self.assertEqual(next_input(q, self.mic, state(), 14), "kill")

    def test_one_roast_no_review_and_no_late_playback(self):
        for event in ("death", "again"):
            for respawn in (False, True):
                self.q.offer(event, 1)
                self.assertFalse(self.q.critical(1.1))
                self.assertIsNone(self.q.update(state(banner=True), 2, generated_only=True))
                self.assertEqual(self.q.update(state(banner=not respawn), 11),
                                 None if respawn else event)
                self.assertTrue(self.q.cached_turn)
                self.assertFalse(self.q.pending)

    def test_quiet_modes_get_only_review(self):
        self.q.roast_only = lambda: False
        self.q.offer("death", 1)
        self.assertEqual(self.q.update(state(banner=True), 2, generated_only=True), "death")
        self.assertFalse(self.q.cached_turn)
        self.assertFalse(self.q.pending)

    def test_no_previous_match_awards(self):
        self.q.offer("assist", 1)
        self.q.offer("kill", 2)
        self.q.offer("match_reset", 3)
        self.assertIsNone(self.q.update(state(), 4))

    def test_audio_only_fades_for_low_hp(self):
        import numpy as np
        from test_codex_speech import isolated_runner
        runner = isolated_runner()
        device = Mock()
        device.write.return_value = False
        for event in ("kill", "assist", "drop", "defense", "death", "danger"):
            self.q.offer(event, runner.now())
            ok = runner.write_interruptible(device, np.ones(6000), self.q, set())
            self.assertEqual(ok, event != "danger")

    def test_mic_blocks_clips_before_first_fragment_and_during_followup(self):
        self.q.offer("kill", 1)
        self.mic.speaking = True
        self.assertIsNone(next_input(self.q, self.mic, state(), 2))
        self.mic.speaking = False
        self.mic.quiet_until = 4
        self.assertIsNone(next_input(self.q, self.mic, state(), 3))
        self.assertEqual(next_input(self.q, self.mic, state(), 5), "kill")

    def test_five_seconds_of_actual_speech_and_hp_override(self):
        import numpy as np
        from test_codex_speech import isolated_runner
        runner = isolated_runner()
        device = Mock()
        device.write.return_value = False
        mic = runner.TurnQueue()
        mic.turn_start = runner.now()
        mic.speaking = True
        chunk = np.ones(6000)
        for _ in range(3):
            mic.observe_voice(True, 64000)
            mic.observe_voice(False, 4096)
        mic.observe_voice(True, 79999)
        self.assertTrue(runner.write_interruptible(device, chunk, self.q, set(), mic))
        mic.observe_voice(True, 1)
        self.assertFalse(runner.write_interruptible(device, chunk, self.q, set(), mic))
        self.assertTrue(runner.write_interruptible(device, chunk, self.q, set()))
        mic.observe_voice(False, 4096)
        self.assertTrue(mic.interrupted())
        mic.turn_start = runner.now()
        self.assertFalse(mic.interrupted())
        self.q.offer("danger", runner.now())
        self.assertFalse(runner.write_interruptible(device, chunk, self.q, set(), mic))

    def test_explicit_stop_behind_queued_question(self):
        import numpy as np
        from concurrent.futures import Future
        from test_codex_speech import isolated_runner
        runner = isolated_runner()
        first, second = Future(), Future()
        mic = runner.TurnQueue(Mock(side_effect=[first, second]))
        mic.continuous = True
        mic.turn_start = 1
        runner.now = Mock(return_value=2)
        mic.enqueue(np.ones(8000))
        first.set_result("What should I buy?")
        self.assertFalse(mic.interrupted())
        mic.enqueue(np.ones(8000))
        second.set_result("Metro, stop!")
        self.assertTrue(mic.interrupted())
        runner.now.return_value = 3
        self.assertEqual(mic.transcript(None, mic.next_turn()), "What should I buy?")
        self.assertEqual(mic.transcript(None, mic.next_turn()), "Metro, stop!")
        self.assertEqual(mic.jobs, {})

    def test_acknowledgment_only_pauses_the_roast(self):
        from fast_reactions import RoastPause
        from test_codex_speech import isolated_runner
        mic = isolated_runner().TurnQueue()
        dead = dict(live=True, banner_confirmed=True, session="s", events=1, gaps=0)
        roast = RoastPause()
        roast.arm(1, dead, 1, "Bro.")
        mic.speaking = True
        self.assertFalse(roast.poll_mic(dead, 3, None, mic))
        mic.speaking = False
        self.assertFalse(roast.poll_mic(dead, 4, b"yeah", mic))
        self.assertTrue(roast.poll_mic(dead, 5, None, mic))
        mic.interrupt_at = 6
        self.assertFalse(roast.poll_mic(dead, 7, None, mic))
        self.assertEqual(roast.remaining, 0)

    def test_subscription_fallback_preserves_order(self):
        with TemporaryDirectory() as folder:
            output = Output("text", folder, Path(folder) / "stop")
            output.worker = Mock()
            for text, priority in [("kill", "clip"), ("answer", "generated"),
                                   ("assist", "clip"), ("move", "danger")]:
                output.show(text, 23, self.q, priority)
            self.assertEqual([x[2] for x in output.queue], ["move", "answer", "kill", "assist"])
            output.close()
