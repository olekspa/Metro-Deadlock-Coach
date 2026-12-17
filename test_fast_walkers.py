import unittest
from tempfile import TemporaryDirectory

from fast_memory import MatchMemory, teaching_context
from fast_walkers import KEYS, read
from test_fast_memory import frame, state


class Walkers(unittest.TestCase):
    def test_read_requires_hud_and_unambiguous_target(self):
        r = {"clock": 20, "hp": 540, "walkers": [k + ":standing" for k in KEYS]}
        self.assertEqual(len(read(r, [frame(20)])), 6)
        self.assertEqual(read(r, [frame(21)]), {})
        self.assertEqual(read(r, [dict(frame(20), map_panel=False)]), {})
        r["walkers"] = [
            "our_blue:standing",
            "our_blue:destroyed",
            "enemy_blue:low",
            "enemy_green:missing",
            None,
        ]
        self.assertEqual(read(r, [frame(20)]), {"enemy_blue": "low"})

    def test_confirm_and_reset(self):
        with TemporaryDirectory() as folder:
            m = MatchMemory(folder, state(60))
            for t in (60, 61, 65):
                m.observe(state(t))
                m.review(
                    frame(t),
                    {"walker_reads": {"enemy_green": "destroyed", "our_yellow": "low"}},
                )
                ctx = m.context(state(t))
                self.assertEqual("enemy_green" in ctx["walker_status"], t == 65)
                self.assertEqual(
                    teaching_context(ctx, [])["walker_status"], ctx["walker_status"]
                )
            for s in (state(81), state(66, life=1), state(66, gap=1)):
                self.assertEqual(set(m.context(s)["walker_status"]), {"enemy_green"})
            m.observe(state(1))
            self.assertEqual(m.context(state(1)), {})
            m.observe(state(2))
            self.assertEqual(m.context(state(2))["walker_status"], {})

    def test_match_pressure_records(self):
        with TemporaryDirectory() as folder:
            m = MatchMemory(folder, state(629))
            for t, lane, target in [
                (629, "yellow", "Walker"),
                (727, "green", "Guardian"),
            ]:
                m.observe(state(t))
                m.review(
                    frame(t),
                    {
                        "sightings": [],
                        "defense": {
                            "lane": lane,
                            "target": target,
                            "earlier": True,
                            "latest": "siege",
                            "player": "away",
                        },
                    },
                )
                status = m.context(state(t))["walker_status"]
                expected = (
                    {"our_yellow": {"clock": 629, "status": "siege"}}
                    if t == 629
                    else {}
                )
                self.assertEqual(status, expected)
            m.played("answer", "Walker down.", 727)
            self.assertEqual(m.context(state(727))["walker_status"], {})

    def test_no_double_counting_or_contradictory_destruction(self):
        with TemporaryDirectory() as folder:
            m = MatchMemory(folder, state(20))
            for t in (20, 20, 24):
                m.observe(state(t))
                m.review(frame(t), {"walker_reads": {"our_blue": "destroyed"}})
                self.assertEqual(bool(m.context(state(t))["walker_status"]), t == 24)
            m.observe(state(29))
            m.review(frame(29), {"walker_reads": {"our_blue": "standing"}})
            self.assertEqual(m.context(state(29))["walker_status"], {})
