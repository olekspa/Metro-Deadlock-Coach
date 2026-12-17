import io
import time
import unittest
from pathlib import Path
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, Mock, patch

from fast_light import choose, Output
from test_codex_speech import isolated_runner
from test_fast_memory import state


class LightTests(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(choose(3072,4096,8),"local")
        self.assertEqual(choose(3071,4096,8),"openai")
        self.assertEqual(choose(None,8192,8),"openai")
        self.assertEqual(choose(8192,3000,8),"openai")
        self.assertEqual(choose(8192,2047,8),"text")
        self.assertEqual(choose(8192,8192,2),"text")

    def test_console_only(self):
        with TemporaryDirectory() as folder:
            out = Output("text",folder,Path(folder)/"stop")
            self.assertIsNone(out.worker)
            out.show("Take cover.",81,None)
            self.assertIn("[1:21] Coach Metro > Take cover.",out.path.read_text())
            out.close()

    def test_auto_text_coaches_without_audio_or_whisper(self):
        runner = isolated_runner()
        flags = runner.arguments(["practice","--auto","--light-output","text","--no-mic"])
        self.assertIsNone(flags.version_d)
        self.assertTrue(flags.adaptive)
        proc = MagicMock()
        proc.stdout = io.StringIO("ready\n")
        runner.subprocess = MagicMock(PIPE=-1)
        runner.subprocess.Popen.return_value.__enter__ = Mock(return_value=proc)
        runner.WhisperModel = Mock(side_effect=AssertionError("STT without microphone"))
        runner.voice = Mock(side_effect=AssertionError("TTS in silent mode"))
        s = state(52)
        s.update(live=True,mode="practice",sample=4,receiving=True)
        with TemporaryDirectory() as tmp, ExitStack() as stack:
            runner.COACH_PRIVATE = Path(tmp)
            runner.STOP_TALK = Path(tmp)/"stop"
            for name in ("fast_scene.practice_state","codex_coach.read_state"):
                stack.enter_context(patch(name,return_value=s))
            for name in ("fast_tactics.Watch","fast_auto.Replay","fast_opening.Director"):
                stack.enter_context(patch(name))
            stack.enter_context(patch("codex_coach.selected_tone",return_value="rage"))
            stack.enter_context(patch("fast_auto.cache",side_effect=AssertionError("audio cache")))
            inbox = stack.enter_context(patch("fast_auto.AutoInbox")).return_value
            inbox.update.side_effect = ["analysis","stop"]
            inbox.count, inbox.gap = s["events"], s["gaps"]
            inbox.stamp, inbox.issue, inbox.line = time.perf_counter(), "lane:blue", "Watch blue."
            runner.run(flags, stack)
            self.assertIn("Watch blue.",(Path(tmp)/"fast"/"live-coach.txt").read_text())

    def test_knowledge_rejects_expired_and_unverified(self):
        from fast_codex import Reference, build
        self.assertEqual(build(None,{"usable":False}),{})
        ref = Reference()
        ref.next_check = time.monotonic()+5
        ref.key = (1,2,0)
        ref.data = {"version":1}
        self.assertEqual(ref.current(),{})

    def test_reference_filters_roster_and_query(self):
        from fast_codex import Reference
        ref = Reference()
        ref.current = Mock(return_value=dict(version=1,item={"Heroic Aura":{"cost":1}},
            hero={"Paige":{"counterplay":"wrong side"},"Bebop":{"counterplay":"cover"}},ability={}))
        memory=dict(roster={"Paige":"ally","Bebop":"enemy"},opening_lane=dict(opponents=["Paige","Bebop"]))
        row=ref.select("Heroic Aura?",memory)
        self.assertEqual(row["opening_counters"],{"Bebop":"cover"})
        self.assertIn("item",row)
        self.assertNotIn("item",ref.select("Heroic Auras?",memory))
