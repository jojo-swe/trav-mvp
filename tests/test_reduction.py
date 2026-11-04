"""Reducerade system: villkor, exakt komprimering och budget."""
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

import atg_export  # noqa: E402
import reduction as R  # noqa: E402


def _ranked(n_legs=7, n=6):
    out = {}
    for leg in range(1, n_legs + 1):
        ps = [0.40, 0.22, 0.14, 0.10, 0.08, 0.06][:n]
        out[leg] = [{"start_number": i + 1, "p": p, "pool_share": p * (1.3 if i == 0 else 0.9)} for i, p in enumerate(ps)]
    return out


def _system(numbers_per_leg):
    return [{"leg": i + 1, "numbers": nums} for i, nums in enumerate(numbers_per_leg)]


class ParseTest(unittest.TestCase):
    def test_parse_abc(self):
        self.assertEqual(R.parse_abc("A>=5,C<=1"), {"A": (5, None), "C": (None, 1)})
        self.assertEqual(R.parse_abc("b=2"), {"B": (2, 2)})
        with self.assertRaises(ValueError):
            R.parse_abc("D>=1")

    def test_parse_interval(self):
        self.assertEqual(R.parse_interval("40-120"), (40.0, 120.0))
        self.assertEqual(R.parse_interval("120–40"), (40.0, 120.0))
        self.assertIsNone(R.parse_interval(""))


class ReduceTest(unittest.TestCase):
    def setUp(self):
        self.ranked = _ranked()
        self.system = _system([[1, 2, 3], [1, 2], [1, 2, 3, 4], [1], [1, 2], [1, 2, 3], [1, 2]])

    def test_abc_rule_holds_on_every_row(self):
        legs = R.make_legs(self.system, self.ranked)
        rows = R.reduce_rows(legs, R.Rules(abc=R.parse_abc("A>=5,C<=1")))
        self.assertTrue(rows)
        for row in rows:
            labels = [h.label for h in row]
            self.assertGreaterEqual(labels.count("A"), 5)
            self.assertLessEqual(labels.count("C"), 1)
        full = list(itertools.product(*legs))
        expected = [r for r in full if [h.label for h in r].count("A") >= 5 and [h.label for h in r].count("C") <= 1]
        self.assertEqual(len(rows), len(expected))

    def test_points_and_base_rules(self):
        legs = R.make_legs(self.system, self.ranked)
        rows = R.reduce_rows(legs, R.Rules(min_base=6, points=(150, 260)))
        for row in rows:
            self.assertGreaterEqual(sum(h.base for h in row), 6)
            self.assertTrue(150 <= sum(h.points for h in row) <= 260)

    def test_payout_needs_pool_share(self):
        ranked = _ranked()
        ranked[1][0]["pool_share"] = None
        legs = R.make_legs(self.system, ranked)
        with self.assertRaises(ValueError):
            R.reduce_rows(legs, R.Rules(payout=(1, 1e9)))

    def test_compression_is_exact(self):
        legs = R.make_legs(self.system, self.ranked)
        rows = R.reduce_rows(legs, R.Rules(abc=R.parse_abc("A>=4,C<=1")))
        coupons = R.compress(rows)
        self.assertLess(len(coupons), len(rows))
        expanded = set()
        for coupon in coupons:
            for combo in itertools.product(*(nums for _, nums in coupon)):
                self.assertNotIn(combo, expanded, "en rad finns i två kuponger")
                expanded.add(combo)
        self.assertEqual(expanded, {tuple(h.number for h in row) for row in rows})

    def test_auto_reduce_fits_budget_and_reports_plain(self):
        ranked = self.ranked

        def build(amount):
            per = 1
            while (per + 1) ** 7 * 0.6 <= amount and per < 6:
                per += 1
            return _system([list(range(1, per + 1))] * 7)

        best = R.auto_reduce(build, ranked, budget=100, row_price=0.6, plain_p=0.001)
        self.assertIsNotNone(best)
        self.assertLessEqual(best["cost_sek"], 100)
        self.assertIn("plain_p_all_correct", best)

    def test_reduced_file_validates(self):
        legs = R.make_legs(self.system, self.ranked)
        coupons = R.compress(R.reduce_rows(legs, R.Rules(abc=R.parse_abc("A>=5"))))
        xml = atg_export.to_atg_xml([atg_export.Coupon(c) for c in coupons], game_type="V75", date="2026-11-28")
        self.assertEqual(xml.count("<v75Coupon"), len(coupons))
        if not shutil.which("xmllint"):
            self.skipTest("xmllint saknas")
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as handle:
            handle.write(xml)
        proc = subprocess.run(
            ["xmllint", "--noout", "--schema", str(ROOT / "tests/fixtures/atg_filebetting_latest.xsd"), handle.name],
            capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
