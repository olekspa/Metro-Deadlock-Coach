import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from fast_auto import Events, AutoInbox
from fast_memory import teaching_context
from fast_student import route, expects_answer, next_input
from test_fast_memory import state


class StudentTests(unittest.TestCase):
    def test_mic_intent(self):
        for text in ("Okay, okay", "uh", "nice", "bye", "thanks", "I blew my plane",
                     "the experience needs more work", "we need more reactions",
                     "check the logs", "it's repeating", "he should be more proactive"):
            self.assertEqual(route(text), "ignore", text)
        for text in ("Hello", "You there", "I need a build", "Where should I go", "Coach, listen", "Map", "What hero am I playing",
                     "Should I rotate", "Check yellow", "What do I buy", "Who killed me",
                     "Metro, tell me about the wave", "Okay yeah how do I fight Bebop",
                     "That was an urn", "You're wrong", "I had to", "I got the kill",
                     "Why did I die", "Help", "Can you hear me", "One more?", "Go in"):
            self.assertIn(route(text), ("direct", "correction"), text)
        for text in ("stop", "stop talking", "please stop coach", "Metro, stop now", "enough"):
            self.assertEqual(route(text), "silence")
        for text in ("shut up", "Metro shut the fuck up", "Coach, be quiet", "stop speaking"):
            self.assertEqual(route(text), "silence")
        for text in ("end session", "stop coaching", "Metro stop listening"):
            self.assertEqual(route(text), "stop")
        for text in ("Should I stop pushing?", "stop repeating that", "how do I stop Bebop?"):
            self.assertNotIn(route(text), ("stop", "silence"))

    def test_clipped_requests_and_unpunctuated_callouts(self):
        from fast_student import ignored_reason
        for text in ("Yellow Walker", "Bebop", "Against McGinnis", "They are pushing",
                     "Okay, now what", "And then what", "Need advice",
                     "My ult is down", "Two in my lane", "You didn't answer",
                     "Go on", "I bought it", "You hear me"):
            self.assertEqual(route(text), "direct", text)
        for text, reason in (("Thanks", "chatter"), ("check logs", "feedback"),
                             ("the weather outside", "unmatched"), ("...", "empty")):
            self.assertEqual(route(text), "ignore")
            self.assertEqual(ignored_reason(text), reason)
        history = [{"kind": "answer", "clock": 21, "line": "Which way?"},
                   {"kind": "danger", "clock": 32, "line": "Back off!"}]
        self.assertEqual(route("The stairs", expects_answer(history, 36)), "answer")
        self.assertFalse(expects_answer(history, 37))
        history.append({"kind": "answer", "clock": 35, "line": "Take cover."})
        self.assertFalse(expects_answer(history, 36))

    def test_answers_to_recent_questions(self):
        history = [dict(kind="answer", clock=30, line="What was your exit?")]
        self.assertEqual(route("The stairs", expects_answer(history, 34)), "answer")
        self.assertEqual(route("The stairs", expects_answer(history, 50)), "ignore")
        self.assertEqual(route("Yeah", True), "answer")
        self.assertEqual(route("Yeah"), "ignore")

    def test_mic_before_coaching_and_awards_after_danger(self):
        e = Events(state(10))
        e.watch = SimpleNamespace(stamp=10, line="Green Walker", issue="defense:green:Walker")
        q = AutoInbox(e)
        mic = SimpleNamespace(speaking=True, next_turn=Mock(return_value=b"audio"))
        for key in ("analysis", "assist", "kill", "defense", "danger"):
            q.offer(key, 10)
        low = state(11)
        low["observation"]["hp"] = 70
        self.assertEqual(next_input(q, mic, low, 11), "danger")
        mic.next_turn.assert_not_called()
        self.assertEqual(next_input(q, mic, state(12), 12), b"audio")
        mic.next_turn.return_value = None
        mic.speaking = False
        for key in ("defense", "analysis"):
            self.assertEqual(next_input(q, mic, state(12), 12), key)
        self.assertEqual(next_input(q, mic, state(13), 13), "assist")
        self.assertEqual(next_input(q, mic, state(14), 14), "kill")

    def test_coaching_uses_verified_teaching_history(self):
        context = dict(as_of=100, visual_assessments=[
            dict(clock=10, issue="isolation"), dict(clock=40, issue="isolation"),
            dict(clock=70, issue="chase")])
        history = [dict(clock=44, kind="answer", line="Sorry about the audio")]
        first = teaching_context(context, history)
        self.assertEqual(first["completed_audio"], [])
        self.assertEqual(first["teaching_focus"]["skill"], "isolation")
        self.assertIsNone(first["teaching_focus"]["taught_at"])
        history.append(dict(clock=58, kind="analysis", topic="isolation", line="Count support."))
        self.assertEqual(teaching_context(context, history)["teaching_focus"]["skill"], "chase")
        context["visual_assessments"].pop()
        self.assertEqual(teaching_context(context, history)["teaching_focus"]["taught_at"], 58)
        history.append(dict(clock=89, kind="analysis", topic="isolation", line="Check support."))
        from fast_tactics import lesson_limit
        self.assertTrue(lesson_limit("isolation", history, 100))
        self.assertFalse(lesson_limit("isolation", history, 300))
        self.assertNotIn("teaching_focus", teaching_context(context, history))
        self.assertNotIn("teaching_focus", teaching_context(dict(context, as_of=300), history))

    def test_conversion_review_only_on_same_life(self):
        import time
        from fast_tactics import Watch, WakeGate
        from test_fast_memory import frame
        for died in (False, True):
            t = time.monotonic()
            w = Watch.__new__(Watch)
            w.gate = WakeGate()
            w.followup = (t-5, 0, 0, "assist")
            w.sent, w.pending, w.last, w.enabled = 20, None, t-5, False
            w.memory, w.replay, w.pool = Mock(), Mock(), Mock()
            w.memory.context.return_value = dict(as_of=50)
            w.memory.playback.return_value = []
            w.replay.snapshot.return_value = [dict(frame(50-i), stamp=t-i) for i in (6, 3, 0)]
            w.poll(state(50, life=int(died)), t)
            self.assertIsNone(w.followup)
            if died:
                w.pool.submit.assert_not_called()
            else:
                frames = w.pool.submit.call_args.args[1]
                self.assertEqual(frames[-1]["match_memory"]["conversion_check"], "assist")
