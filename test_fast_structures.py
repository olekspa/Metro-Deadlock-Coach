import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from fast_codex import reference
from fast_memory import MatchMemory, teaching_context
from fast_reactions import speech_text
from fast_structure_cv import POSITIONS, collect, measure
from fast_walkers import local_update, read, snapshot
from test_fast_memory import frame, state


def fixture(reverse=False):
    img = np.zeros((512, 512, 3), dtype="uint8")
    outer = [(60, 180, 100), (50, 220, 245)]
    if reverse:
        outer.reverse()
    for name, points in POSITIONS.items():
        for (x, y), color in zip(points, [outer[0], (220, 190, 50), outer[1]]):
            if name.startswith("enemy"):
                color = (35, 70, 220)

            def diamond(r, c, x=x, y=y):
                cv2.fillConvexPoly(
                    img, np.array([(x - r, y), (x, y + r), (x + r, y), (x, y - r)]), c
                )

            if "walker" in name:
                diamond(19, color)
                diamond(9, (0, 0, 0))
            else:
                diamond(12, color)
    return img


class StructureTests(unittest.TestCase):
    def test_both_sides_and_orientation(self):
        for flip in (False, True):
            img = fixture(flip)
            cv2.circle(img, (140, 359), 29, (0, 0, 170), 10)
            for x in (127 - 24, 127 + 24):
                cv2.circle(img, (x, 205), 3, (150, 210, 245), -1)
            d = {}
            for t in (20, 21):
                local_update(d, frame(t), measure(img))
            for kind in ("walker", "guardian"):
                self.assertEqual(len(snapshot(d, state(21), 21, kind)), 6)
                self.assertEqual(snapshot(d, state(27), 27, kind), {})
            color = "yellow" if flip else "green"
            self.assertEqual(
                snapshot(d, state(21), 21)["our_" + color]["status"], "attacked"
            )
            self.assertEqual(
                snapshot(d, state(21), 21, "guardian")["enemy_" + color]["status"],
                "wave",
            )
            self.assertFalse(measure(np.zeros_like(img)))

    def test_corroborated_guardian_and_context(self):
        with tempfile.TemporaryDirectory() as folder:
            m = MatchMemory(folder, state(20))
            for t in (20, 24):
                m.observe(state(t))
                r = read(
                    {"clock": t, "hp": 540, "guardians": ["enemy_blue:destroyed"]},
                    [frame(t)],
                    "guardians",
                )
                m.review(frame(t), {"guardian_reads": r})
            ctx = teaching_context(m.context(state(25)), [])
            self.assertEqual(
                ctx["guardian_status"]["enemy_blue"]["status"], "destroyed"
            )
            self.assertEqual(ctx["walker_status"], {})
            for t in (26, 27):
                m.observe(state(t))
                m.portrait_result(frame(t), {"structures": measure(fixture())})
            self.assertEqual(
                m.context(state(27))["guardian_status"]["enemy_blue"]["status"],
                "standing",
            )
            self.assertEqual(m.context(state(40))["guardian_status"], {})

    def test_alert_routes_to_defense_and_model(self):
        import fast_board

        with tempfile.TemporaryDirectory() as folder:
            m = MatchMemory(folder, state(20))
            img = fixture()
            for t in (20, 21):
                if t == 21:
                    cv2.circle(img, (140, 359), 29, (0, 0, 170), 10)
                m.observe(state(t))
                board = m.portrait_result(
                    frame(t), {"structures": measure(img), "icons": []}
                )
            choice = fast_board.choose(
                board, {}, [], {}, 21, lambda lines, history: lines[0]
            )
            self.assertEqual(choice[0], "defense:green:Walker")
            self.assertEqual(
                teaching_context(m.context(state(21)), [])["walker_status"][
                    "our_green"
                ]["status"],
                "attacked",
            )

    def test_collector(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, COACHMETRO_COLLECT_MAPS="1"),
        ):
            old = Path.cwd()
            try:
                os.chdir(folder)
                for t in (0, 1, 2, 3):
                    collect(fixture(), frame(t))
                self.assertEqual(
                    len(list(Path("private/fast/maps-match").glob("*.jpg"))), 2
                )
            finally:
                os.chdir(old)

    def test_shrine_calls(self):
        with patch.object(reference, "current", return_value=None):
            self.assertIn("shrines", reference.select("Activate shrine?", {}))
        for line in (
            "Wraith, activate the shrine.",
            "Stand beside the shrine and interact with it.",
            "Finish activating the shrine.",
            "Press E at the friendly shrine.",
        ):
            self.assertFalse(speech_text(line, proactive=True))
            self.assertIn("no activation", speech_text(line))
        self.assertEqual(speech_text("Defend the shrine."), "Defend the shrine.")
