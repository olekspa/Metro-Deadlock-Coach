import unittest
from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock

from fast_roster import team_answer
from fast_student import route
from fast_vocabulary import GENERAL, normalize_question, vocabulary
from test_codex_speech import isolated_runner


class Vocabulary(unittest.TestCase):
    def test_dynamic(self):
        memory = SimpleNamespace(data={}, lock=RLock(), rollback=None)
        self.assertEqual(vocabulary(memory), GENERAL)
        memory.data.update(
            locked_hero="Warden",
            local_slots=[
                "Warden",
                "Ivy",
                "",
                "",
                "",
                "",
                "Bebop",
                "Vindicta",
                "",
                "",
                "",
                "",
            ],
        )
        self.assertEqual(
            vocabulary(memory)[len(GENERAL) :],
            " Playing: Warden. Allies: Ivy. Enemies: Bebop, Vindicta.",
        )
        memory.data["local_slots"][6] = "Wraith"
        self.assertIn("Enemies: Wraith, Vindicta.", vocabulary(memory))
        memory.rollback = 0
        self.assertEqual(vocabulary(memory), GENERAL)
        memory.rollback = None
        memory.data = {}
        self.assertEqual(vocabulary(memory), GENERAL)

    def test_default(self):
        runner = isolated_runner()
        self.assertEqual(runner.arguments(["bench"]).stt, "base.en")
        self.assertEqual(runner.arguments(["bench", "--stt", "tiny.en"]).stt, "tiny.en")
        model = Mock()
        model.transcribe.return_value = ([], None)
        runner.transcribe(model, [])
        self.assertEqual(model.transcribe.call_args.kwargs["initial_prompt"], GENERAL)

    def test_actual_fragments(self):
        for text in [
            "Vindicta, my team.",
            "Vindicta on my team.",
            "Is Vindicta on my team?",
        ]:
            q = normalize_question(text)
            self.assertEqual(route(q), "direct")
            self.assertEqual(
                team_answer(q, {"Vindicta": "enemy"}), "Vindicta is on the enemy team."
            )
            self.assertEqual(
                team_answer(q, {"Vindicta": "ally"}), "Vindicta is on your team."
            )
            self.assertIsNone(team_answer(q, {}))
        self.assertEqual(
            normalize_question("Who is my late-book partner?"),
            "Who is my lane partner?",
        )
        self.assertEqual(
            normalize_question("I saw Vindicta on my team."),
            "I saw Vindicta on my team.",
        )
