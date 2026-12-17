"""Offline contract tests. Never import device or model runtimes."""

import base64
import importlib.util
import io
import json
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import numpy as np

from codex_speech import BLOCK, RATE, SpeechClient, Utterance, script


def isolated_runner():
    spec = importlib.util.spec_from_file_location(
        "offline_runner", Path(__file__).with_name("fast_coach.py")
    )
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(
        "sys.modules",
        {
            "sounddevice": SimpleNamespace(),
            "soundfile": SimpleNamespace(),
            "faster_whisper": SimpleNamespace(WhisperModel=None),
            "sherpa_onnx": None,
            "pocket_tts": None,
            "version_d": None,
        },
    ):
        spec.loader.exec_module(mod)
    return mod


class SpeechTests(unittest.TestCase):
    def test_simulated_handoff(self):
        # Pipes, STT, voice and file output are all memory-only test doubles.
        runner = isolated_runner()
        flags = ["--codex-speech", "--stt", "base.en", "bench", "--runs", "1"]
        args = runner.arguments(flags)
        runner.WhisperModel = Mock()
        runner.WhisperModel.return_value.transcribe.return_value = (
            [SimpleNamespace(text="Do I push?")],
            None,
        )
        runner.sf.write = Mock()
        text = MagicMock()
        text.stdout = io.StringIO(
            'ready\n{"answer":"Back off.", "hud_clock":null,"image_clock":null,"review_clocks":[]}\n'
        )
        runner.subprocess = Mock(PIPE=-1)
        runner.subprocess.Popen.return_value = MagicMock()
        runner.subprocess.Popen.return_value.__enter__.return_value = text
        audio = Mock()
        audio.stream.return_value = iter([np.ones(4800, dtype=np.float32)])
        with (
            patch("codex_speech.SpeechClient", return_value=audio),
            patch.object(Path, "mkdir"),
            patch.object(Path, "exists", return_value=False),
            redirect_stdout(io.StringIO()),
            ExitStack() as cleanup,
        ):
            runner.run(args, cleanup)
        self.assertEqual(
            runner.subprocess.Popen.call_args.args[0][-3:],
            ["gpt-6-luna", "demo", "codex-speech"],
        )
        self.assertTrue(runner.WhisperModel.call_args.kwargs["local_files_only"])
        self.assertEqual(json.loads(text.stdin.write.call_args.args[0]), "Do I push?")
        audio.stream.assert_called_once_with("Back off.")
        audio.close.assert_called_once()
        audio.metrics.assert_called_once()
        self.assertIn("codex-speech-", str(runner.sf.write.call_args.args[0]))

    def test_modes(self):
        runner = isolated_runner()
        auto = runner.arguments(["--codex-speech", "practice", "--auto"])
        self.assertTrue(auto.vision)
        self.assertTrue(auto.hands_free)
        self.assertFalse(auto.adaptive or auto.version_d)
        self.assertEqual(auto.model, "gpt-6-luna")
        self.assertTrue(
            runner.arguments(["--codex-speech", "practice", "--hands-free"]).hands_free
        )
        local = runner.arguments(["practice", "--auto"])
        self.assertTrue(local.adaptive)
        self.assertEqual(local.version_d, "local")
        self.assertFalse(local.codex_speech)

    def test_no_mixed_tts(self):
        runner = isolated_runner()
        for flags in (
            ["--version-d", "2080"],
            ["--adaptive"],
            ["--reference", "x.wav"],
            ["--voice", "marius"],
            ["--pocket"],
            ["--hands-free"],
            ["--auto"],
        ):
            with (
                self.subTest(flags=flags),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                runner.arguments(["--codex-speech", "bench", *flags])

    def test_script_only(self):
        self.assertEqual(
            script({"text": "  Hold\nthere. ", "level": 5, "jpeg": "secret"}),
            "Hold there.",
        )
        for invalid in (" ", "x" * 321, 3):
            with self.assertRaises(ValueError):
                script(invalid)

    def test_no_silence_or_early_end(self):
        turn = Utterance("Don't push!")
        turn.receive(b"\x00\x00" * RATE, False, 1)
        self.assertFalse(turn.finished(50))
        self.assertEqual(list(turn.blocks()), [])
        turn.receive(b"\x10\x01" * BLOCK, True, 2)
        self.assertEqual(list(turn.blocks()), [])
        turn.turn_finished = True
        self.assertFalse(turn.finished(2.6))
        turn.parts.extend([" Don't", " push."])
        self.assertTrue(turn.match())
        self.assertTrue(turn.finished(2.6))
        turn.receive(b"\x10\x01" * BLOCK, True, 2.7)
        self.assertFalse(turn.finished(2.8))
        raw = b"".join(base64.b64decode(b) for b in turn.blocks(True))
        self.assertEqual(len(raw), (2 * BLOCK + int(RATE * 0.06)) * 2)
        self.assertEqual(turn.samples, len(raw) // 2)

    def test_transcript_mismatch_and_bound(self):
        turn = Utterance("Turn left.")
        self.assertIsNone(turn.match())
        turn.parts.append("Turn right!")
        self.assertFalse(turn.match())
        turn.receive(b"ab", True, 0)
        self.assertTrue(turn.finished(1.3))
        with self.assertRaises(ValueError):
            turn.receive(b"ab" * (RATE * 20), True, 1.4)

    def test_ipc_is_text_only(self):
        client = object.__new__(SpeechClient)
        client.number = 0
        client.record = Mock()
        pipe = io.BytesIO()
        client.process = SimpleNamespace(stdin=pipe)
        client._next = Mock(
            side_effect=[
                {"id": 1, "pcm": base64.b64encode(b"\0@\0\xc0").decode()},
                {"id": 1, "done": 2, "match": True, "transcript": "Stop."},
            ]
        )
        blocks = list(
            client.stream({"text": "Stop.", "jpeg": "secret", "student": "raw"})
        )
        self.assertEqual(json.loads(pipe.getvalue()), {"id": 1, "text": "Stop."})
        np.testing.assert_array_equal(blocks[0], [0.5, -0.5])
        self.assertEqual(client.record.call_args.kwargs["transcript_match"], True)
        client._next = Mock(return_value={"id": 1, "pcm": "AAA="})
        with self.assertRaises(RuntimeError):
            list(client.stream("Second line."))

    def test_freshness_and_identity(self):
        state = dict(
            session="A",
            events=2,
            gaps=0,
            banner_confirmed=False,
            observation={"clock": 80, "respawn_banner": False},
        )
        frame = dict(session="A", clock=77, stamp=100, life=2, gap=0)
        valid = SpeechClient.still_relevant
        self.assertTrue(valid({"scene": frame}, state, 103))
        for change in (
            dict(session="B"),
            dict(clock=74),
            dict(stamp=95),
            dict(stamp=105),
            dict(gap=1),
            dict(life=1),
        ):
            self.assertFalse(valid({"scene": dict(frame, **change)}, state, 103))
        self.assertFalse(valid({"review": 2}, state, 103))
        self.assertTrue(valid({"review": 2}, dict(state, banner_confirmed=True), 103))
        for q in ("Whom am I playing?", "Which hero?", "What did I just do?"):
            self.assertTrue(SpeechClient.needs_view(q))
        self.assertFalse(SpeechClient.needs_view("Why?"))

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.runner = isolated_runner()
        self.runner.now = Mock(return_value=0)
        self.q = self.runner.TurnQueue()

    def test_busy_speaker_and_slow_playback(self):
        for i in range(10):
            self.runner.now.return_value = i
            self.q.enqueue(np.full(16000, i, dtype=np.float32))
        self.runner.now.return_value = 25
        merged = self.q.next_turn()
        np.testing.assert_array_equal(merged[::16000], np.arange(10))
        self.assertIsNone(self.q.next_turn())
        self.assertEqual(self.q.samples, 0)

    def test_short_pause_and_bounded_wait(self):
        self.q.enqueue(np.ones(8000))
        self.assertIsNone(self.q.next_turn())
        self.q.speaking = True
        self.runner.now.return_value = 1
        self.assertIsNone(self.q.next_turn())
        self.runner.now.return_value = 2.1
        self.assertEqual(len(self.q.next_turn()), 8000)

    def test_batch_limits(self):
        for i in range(3):
            self.q.enqueue(np.ones(160000))
        self.runner.now.return_value = 7
        self.q.enqueue(np.ones(8000))
        self.runner.now.return_value = 9
        self.assertEqual([len(self.q.next_turn()) for _ in range(3)], [320000,160000,8000])

    def test_overflow_logged(self):
        with redirect_stdout(io.StringIO()) as log:
            for i in range(33):
                self.q.enqueue(np.ones(8000))
        self.assertIn('overflow', log.getvalue())
        self.assertEqual(len(self.q.pending), 32)
