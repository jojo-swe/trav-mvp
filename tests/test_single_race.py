"""Enskilda lopp: placeringssannolikheter, förslag och ATG-fil."""
from __future__ import annotations

import itertools
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import single_race as sr  # noqa: E402
from predict_race import pick_race_from_calendar  # noqa: E402

RUNNERS = [
    sr.Runner(1, "A", 0.40, 2.3, 1.3),
    sr.Runner(2, "B", 0.25, 3.5, 1.6),
    sr.Runner(3, "C", 0.15, 7.5, 2.4),
    sr.Runner(4, "D", 0.10, 9.0, 3.0),
    sr.Runner(5, "E", 0.06, 15.0, 4.0),
    sr.Runner(6, "F", 0.03, 30.0, 6.0),
    sr.Runner(7, "G", 0.01, 80.0, 12.0),
]


class FinishModelTest(unittest.TestCase):
    def test_probabilities_are_consistent(self):
        m = sr.FinishModel(RUNNERS)
        nums = list(m.p)
        self.assertAlmostEqual(sum(m.exacta(a, b) for a, b in itertools.permutations(nums, 2)), 1.0)
        self.assertAlmostEqual(sum(m.trifecta(*c) for c in itertools.permutations(nums, 3)), 1.0)
        self.assertAlmostEqual(sum(m.top_k(n, 2) for n in nums), 2.0)
        self.assertAlmostEqual(sum(m.top_k(n, 3) for n in nums), 3.0)
        self.assertEqual(m.order(3), [1, 2, 3])

    def test_discount_lowers_favourite_second_place(self):
        harville = sr.FinishModel(RUNNERS, lam2=1.0, lam3=1.0)
        discounted = sr.FinishModel(RUNNERS)
        self.assertLess(discounted.exacta(2, 1), harville.exacta(2, 1))

    def test_places_paid(self):
        self.assertEqual(sr.places_paid(7), 3)
        self.assertEqual(sr.places_paid(6), 2)


class TipsTest(unittest.TestCase):
    def test_every_bet_type(self):
        for bet in sr.SINGLE_RACE_TYPES:
            with self.subTest(bet=bet):
                tips = sr.race_tips(RUNNERS, bet, budget=60)
                self.assertTrue(sr.notation(tips))
                self.assertTrue(sr.render(tips))

    def test_combo_systems_respect_budget(self):
        for bet in ("TVILLING", "KOMB", "TRIO"):
            system = sr.race_tips(RUNNERS, bet, budget=40)["system"]
            self.assertLessEqual(system["cost_sek"], 40)
            self.assertGreater(system["p_hit"], 0)

    def test_invalid_stake_is_refused(self):
        with self.assertRaises(ValueError):
            sr.race_tips(RUNNERS, "TRIO", stake=3)

    def test_value_needs_real_edge(self):
        tips = sr.race_tips(RUNNERS, "VINNARE")
        self.assertTrue(all(h["edge"] >= 1.10 for h in tips["value"]))

    def test_xml_validates(self):
        if not shutil.which("xmllint"):
            self.skipTest("xmllint saknas")
        for bet in ("TVILLING", "KOMB", "TRIO"):
            xml = sr.to_atg_xml(sr.race_tips(RUNNERS, bet, budget=40), date="2026-11-07", trackcode=9, raceno=5)
            with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as handle:
                handle.write(xml)
            proc = subprocess.run(
                ["xmllint", "--noout", "--schema", str(ROOT / "tests/fixtures/atg_filebetting_latest.xsd"), handle.name],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, f"{bet}: {proc.stderr}")


class CalendarTest(unittest.TestCase):
    CAL = {
        "games": {"V85": [{"id": "V85_2026-11-07_9_5"}]},
        "tracks": [
            {"id": 5, "name": "Solvalla", "sport": "trot", "countryCode": "SE",
             "races": [{"id": "2026-11-07_5_1", "number": 1, "status": "upcoming"}]},
            {"id": 9, "name": "Bergsåker", "sport": "trot", "countryCode": "SE",
             "races": [{"id": "2026-11-07_9_1", "number": 1, "status": "results"},
                       {"id": "2026-11-07_9_2", "number": 2, "status": "upcoming"}]},
        ],
    }

    def test_defaults_to_v_game_track_and_next_race(self):
        self.assertEqual(pick_race_from_calendar(self.CAL, race_no=None, track=None), "2026-11-07_9_2")

    def test_track_and_number(self):
        self.assertEqual(pick_race_from_calendar(self.CAL, race_no=1, track="solv"), "2026-11-07_5_1")


if __name__ == "__main__":
    unittest.main()
