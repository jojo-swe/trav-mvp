"""Kalibrering får inte klippa en lägre råsannolikhet till 1."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from sklearn.isotonic import IsotonicRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from decision_layer import RULE_SOURCE_TEXT, RowCandidate, decide  # noqa: E402
from mvp_core import apply_calibrator  # noqa: E402
from news_signal import gather_news  # noqa: E402


class CalibrationTest(unittest.TestCase):
    def test_out_of_range_and_saturated_one_keep_raw(self):
        calibrator = IsotonicRegression(out_of_bounds="nan")
        calibrator.fit(np.array([0.2, 0.5, 0.7]), np.array([0, 0, 1]))
        raw = np.array([0.95, 0.7, 0.5])
        out = apply_calibrator(calibrator, raw)
        self.assertAlmostEqual(out[0], 0.95)
        self.assertAlmostEqual(out[1], 0.7)
        self.assertLess(out[0], 1.0)
        self.assertLess(out[1], 1.0)
        self.assertLess(float(out[2]), 1.0)

    def test_in_range_values_below_one_pass_through(self):
        calibrator = IsotonicRegression(out_of_bounds="nan")
        calibrator.fit(np.array([0.1, 0.4, 0.6]), np.array([0.05, 0.2, 0.3]))
        out = apply_calibrator(calibrator, np.array([0.4]))
        self.assertAlmostEqual(out[0], 0.2)
        self.assertLess(out[0], 1.0)


class NewsAndDecisionTest(unittest.TestCase):
    def test_failed_search_sets_a_visible_warning(self):
        with patch("news_signal._search", return_value=[]):
            signal = gather_news(track_name="Bjerke", horse_names=["Voje Lotta"], max_entity_queries=1)
        self.assertTrue(signal.failed)
        self.assertIn("VARNING", signal.warning)
        self.assertEqual(signal.adjustments, {})

    def test_heuristic_names_the_rule_as_source(self):
        verdict = decide(
            [RowCandidate(1, "1:3-2:4", 0.2), RowCandidate(2, "1:3-2:5", 0.2)],
            legs_open=2,
        )
        self.assertEqual(verdict.source, "heuristic_fallback")
        self.assertIn(RULE_SOURCE_TEXT, verdict.rationale)
        self.assertIn("Källa: regel", verdict.rationale)


if __name__ == "__main__":
    unittest.main()
