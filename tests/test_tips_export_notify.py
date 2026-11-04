"""Spikar, system inom budget, ATG-export och notiser."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import atg_export  # noqa: E402
import notify  # noqa: E402
from mvp_core import (  # noqa: E402
    CURRENT_ODDS_FEATURES,
    FEATURES,
    Blend,
    _race_codes,
    blend_probabilities,
    fit_blend,
    market_probabilities,
)
from tips import ROW_PRICE, build_system, correct_distribution, leg_tips, tips_summary  # noqa: E402

XSD = ROOT / "tests" / "fixtures" / "atg_filebetting_latest.xsd"


def _scored(legs: list[list[tuple[float, float | None]]], **extra) -> pd.DataFrame:
    """legs: per avdelning en lista (model_p, pool_share). Startnummer 1, 2, …"""
    rows = []
    for leg, horses in enumerate(legs, start=1):
        for number, (p, pool) in enumerate(horses, start=1):
            rows.append(
                {
                    "leg": leg,
                    "race_id": f"r{leg}",
                    "start_number": number,
                    "horse_name": f"H{leg}-{number}",
                    "model_p": p,
                    "market_p": p,
                    "market_source": extra.get("source", "odds"),
                    "pool_share": pool,
                    "pool_value": (p / pool) if pool else np.nan,
                    "value": 1.0,
                    "prior_starts": extra.get("prior", 10),
                    "life_starts": extra.get("prior", 10),
                    "recent_unplaced_rate": extra.get("unplaced", 0.2),
                }
            )
    return pd.DataFrame(rows)


class SpikeTest(unittest.TestCase):
    def test_strong_spike_and_open_leg(self):
        scored = _scored([[(0.6, 0.5), (0.2, 0.3), (0.2, 0.2)], [(0.3, 0.3), (0.3, 0.3), (0.4, 0.4)]])
        tips = leg_tips(scored)
        self.assertEqual(tips[0].spike_level, "stark")
        self.assertEqual(tips[1].spike_level, "")

    def test_no_spike_without_market_or_with_many_gallops(self):
        legs = [[(0.6, 0.5), (0.2, 0.3), (0.2, 0.2)]]
        self.assertEqual(leg_tips(_scored(legs, source="none"))[0].spike_level, "")
        self.assertEqual(leg_tips(_scored(legs, unplaced=0.6))[0].spike_level, "")
        self.assertEqual(leg_tips(_scored(legs, prior=1))[0].spike_level, "")

    def test_overplayed_favourite_is_flagged(self):
        tips = leg_tips(_scored([[(0.5, 0.8), (0.25, 0.1), (0.25, 0.1)]]))
        self.assertIn("överspelad", tips[0].spike_note)


class SystemTest(unittest.TestCase):
    def test_respects_budget_and_keeps_strong_spike_single(self):
        legs = [[(0.7, 0.6), (0.2, 0.2), (0.1, 0.2)]] + [
            [(0.25, 0.25), (0.25, 0.25), (0.2, 0.2), (0.15, 0.15), (0.15, 0.15)] for _ in range(7)
        ]
        tips = leg_tips(_scored(legs))
        system = build_system(tips, game_type="V85", budget=100, mode="prob")
        self.assertLessEqual(system["n_rows"] * ROW_PRICE["V85"], 100 + 1e-9)
        self.assertEqual(system["legs"][0]["numbers"], [1])
        self.assertGreater(system["n_rows"], 1)
        self.assertEqual(len(system["legs"][0]["reserves"]), 2)
        self.assertNotIn(1, system["legs"][0]["reserves"])

    def test_value_mode_prefers_underplayed_horse(self):
        legs = [[(0.30, 0.50), (0.28, 0.08), (0.42, 0.42)]]
        tips_prob = leg_tips(_scored(legs))
        tips_value = leg_tips(_scored(legs))
        prob = build_system(tips_prob, game_type="V3", budget=20, mode="prob")
        value = build_system(tips_value, game_type="V3", budget=20, mode="value")
        self.assertEqual(prob["legs"][0]["numbers"], [1, 3])
        self.assertIn(2, value["legs"][0]["numbers"])

    def test_value_mode_keeps_strong_spike_on_top_horse(self):
        legs = [[(0.50, 0.62), (0.27, 0.05), (0.23, 0.33)], [(0.5, 0.5), (0.3, 0.3), (0.2, 0.2)]]
        tips = leg_tips(_scored(legs))
        self.assertEqual(tips[0].spike_level, "stark")
        system = build_system(tips, game_type="V3", budget=10, mode="value")
        self.assertEqual(system["legs"][0]["numbers"], [1])

    def test_news_adjustment_updates_pool_value(self):
        from predict_live import apply_news_adjustments

        scored = _scored([[(0.5, 0.5), (0.5, 0.25)]])
        out = apply_news_adjustments(scored, {"H1-1": 0.5})
        expected = out["model_p"] / out["pool_share"]
        self.assertTrue(np.allclose(out["pool_value"], expected))

    def test_correct_distribution_sums_to_one(self):
        dist = correct_distribution([0.8, 0.5, 0.3])
        self.assertAlmostEqual(sum(dist), 1.0)
        self.assertAlmostEqual(dist[3], 0.8 * 0.5 * 0.3)

    def test_summary_has_keys_notify_expects(self):
        summary = tips_summary(_scored([[(0.65, 0.5), (0.35, 0.5)]] * 3), game_type="V3", budget=40)
        self.assertIn("notation", summary["system"])
        self.assertIn("cost_sek", summary["system"])
        self.assertTrue(summary["spikes"])


class MarketBlendTest(unittest.TestCase):
    def test_model_features_have_no_current_odds(self):
        self.assertFalse(set(FEATURES) & set(CURRENT_ODDS_FEATURES))

    def test_market_gate_odds_pool_none(self):
        df = pd.DataFrame(
            {
                "race_id": ["a"] * 3 + ["b"] * 3 + ["c"] * 3,
                "market_implied_prob": [0.5, 0.3, 0.2, np.nan, np.nan, 0.9, np.nan] + [np.nan] * 2,
                "market_share_pool": [np.nan] * 3 + [0.6, 0.3, 0.1] + [np.nan] * 3,
            }
        )
        market, source = market_probabilities(df)
        self.assertEqual(list(source), ["odds"] * 3 + ["pool"] * 3 + ["none"] * 3)
        self.assertAlmostEqual(market[:3].sum(), 1.0)
        self.assertAlmostEqual(market[3:6].sum(), 1.0)
        self.assertTrue(np.isnan(market[6:]).all())

    def test_blend_sums_to_one_per_race_and_follows_market(self):
        raw = np.array([0.2, 0.2, 0.2, 0.3, 0.1])
        market = np.array([0.6, 0.3, 0.1, np.nan, np.nan])
        codes, n = _race_codes(["a", "a", "a", "b", "b"])
        p = blend_probabilities(raw, market, codes, n, Blend(a=0.2, b=1.0, c=1.0))
        self.assertAlmostEqual(p[:3].sum(), 1.0)
        self.assertAlmostEqual(p[3:].sum(), 1.0)
        self.assertGreater(p[0], p[1])
        self.assertGreater(p[3], p[4])

    def test_fit_blend_recovers_market_weight(self):
        rng = np.random.default_rng(0)
        rows_raw, rows_mkt, rows_rid, rows_won = [], [], [], []
        for race in range(400):
            m = rng.dirichlet(np.ones(8))
            winner = rng.choice(8, p=m)
            rows_raw += list(rng.uniform(0.05, 0.2, 8))
            rows_mkt += list(m)
            rows_rid += [race] * 8
            rows_won += [1 if i == winner else 0 for i in range(8)]
        blend = fit_blend(rows_raw, rows_mkt, rows_rid, rows_won)
        self.assertGreater(blend.b, 0.7)
        self.assertLess(abs(blend.a), 0.5)


class ExportTest(unittest.TestCase):
    NOW = datetime(2026, 11, 4, 12, 0, 0)

    def _valid(self, xml: str) -> None:
        if not shutil.which("xmllint"):
            self.skipTest("xmllint saknas")
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as handle:
            handle.write(xml)
        proc = subprocess.run(
            ["xmllint", "--noout", "--schema", str(XSD), handle.name], capture_output=True, text=True
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_parse_and_format(self):
        legs = atg_export.parse_coupon("1:3/5-2:4,7 3:1")
        self.assertEqual(legs, [(1, [3, 5]), (2, [4, 7]), (3, [1])])
        self.assertEqual(atg_export.format_coupon(legs), "1:3/5-2:4/7-3:1")
        with self.assertRaises(atg_export.ExportError):
            atg_export.parse_coupon("1:3-1:4")

    def test_marks_and_crc(self):
        self.assertEqual(atg_export.marks_string([2, 4, 11]), "010100000010000")
        self.assertEqual(atg_export.crc16_arc(b"123456789"), 0xBB3D)

    def test_xml_validates_for_each_game_type(self):
        cases = {
            "V75": ("1:3/5-2:4-3:1/2/7-4:6-5:2-6:9-7:11", None),
            "V85": ("1:1/16-2:1-3:1-4:1-5:1-6:1-7:1-8:1", 7),
            "V86": ("1:1-2:2-3:3-4:4-5:5-6:6-7:7-8:8", 5),
            "V64": ("1:1-2:2-3:3-4:4-5:5-6:6", None),
            "V5": ("1:1-2:2-3:3-4:4-5:5", 5),
            "V4": ("1:1-2:2-3:3-4:4", 5),
            "V3": ("1:1-2:2-3:20", 5),
            "DD": ("1:1/2-2:3", None),
        }
        for game_type, (notation, track) in cases.items():
            with self.subTest(game_type=game_type):
                coupon = atg_export.Coupon(atg_export.parse_coupon(notation), {1: [9, 10]})
                xml = atg_export.to_atg_xml(
                    [coupon], game_type=game_type, date="2026-11-28", trackcode=track, now=self.NOW
                )
                self._valid(xml)

    def test_v85_needs_trackcode_and_right_leg_count(self):
        coupon = atg_export.Coupon(atg_export.parse_coupon("1:1-2:1-3:1-4:1-5:1-6:1-7:1-8:1"))
        with self.assertRaises(atg_export.ExportError):
            atg_export.to_atg_xml([coupon], game_type="V85", date="2026-11-28")
        short = atg_export.Coupon(atg_export.parse_coupon("1:1-2:1"))
        with self.assertRaises(atg_export.ExportError):
            atg_export.to_atg_xml([short], game_type="V75", date="2026-11-28")

    def test_filename_carries_checksum(self):
        xml = atg_export.to_atg_xml(
            [atg_export.Coupon(atg_export.parse_coupon("1:1-2:2-3:3-4:4-5:5-6:6-7:7"))],
            game_type="V75",
            date="2026-11-28",
            now=self.NOW,
        )
        name = atg_export.atg_filename(xml, "V75", "2026-11-28")
        self.assertRegex(name, r"^trav-mvp_V75_2026-11-28_[0-9A-F]{4}\.xml$")
        self.assertTrue(name.endswith(f"{atg_export.crc16_arc(xml.encode()):04X}.xml"))

    def test_extension_payload_has_race_ids(self):
        payload = atg_export.extension_payload(
            [(1, [3]), (2, [4, 5])], game_type="dd", race_ids={1: "r1", 2: "r2"}, trackcode=7
        )
        self.assertEqual(payload["game_type"], "DD")
        self.assertEqual(payload["legs"][1]["race_id"], "r2")


class _FakeResponse(io.BytesIO):
    def __init__(self, body: str, status: int = 200):
        super().__init__(body.encode())
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class NotifyTest(unittest.TestCase):
    def test_telegram_chunks_and_escapes(self):
        sent = []

        def opener(request, timeout):
            sent.append(json.loads(request.data))
            self.assertIn("/botTOKEN123/sendMessage", request.full_url)
            return _FakeResponse('{"ok": true}')

        text = "<rad>\n" + ("x" * 3000 + "\n") * 3
        result = notify.send_telegram(text, token="TOKEN123", chat_id="42", opener=opener)
        self.assertTrue(result.ok)
        self.assertGreaterEqual(len(sent), 2)
        self.assertIn("&lt;rad&gt;", sent[0]["text"])
        self.assertEqual(sent[0]["parse_mode"], "HTML")

    def test_errors_never_contain_the_token(self):
        def opener(request, timeout):
            return _FakeResponse('{"ok": false, "description": "bad TOKEN123"}', status=401)

        result = notify.send_telegram("hej", token="TOKEN123", chat_id="42", opener=opener)
        self.assertFalse(result.ok)
        self.assertNotIn("TOKEN123", result.detail)

    def test_missing_config_is_a_result_not_an_exception(self):
        result = notify.send_slack("hej", webhook_url="", bot_token="", channel="")
        self.assertFalse(result.ok)

    def test_slack_webhook(self):
        def opener(request, timeout):
            body = json.loads(request.data)
            self.assertLessEqual(len(body["blocks"]), 50)
            return _FakeResponse("ok")

        result = notify.send_slack("rad 1\nrad 2", webhook_url="https://hooks.example.invalid/x", opener=opener)
        self.assertTrue(result.ok)

    def test_summary_lines_for_full_and_refused_payload(self):
        full = {
            "found": True,
            "game_type": "V85",
            "date": "2026-11-07",
            "track_name": "Solvalla",
            "enkelrad": "1:1-2:2",
            "system": {"notation": "1:1-2:2/3", "n_rows": 2, "cost_sek": 1.0},
            "spikes": [{"leg": 1, "start_number": 1, "horse_name": "A", "p": 0.6, "pool_share": 0.5}],
            "value_horses": [],
            "warnings": ["Historiken är gammal"],
        }
        lines = notify.summary_lines(full)
        self.assertTrue(any("System: 1:1-2:2/3" in line for line in lines))
        self.assertTrue(any("Avd 1 #1 A" in line for line in lines))
        self.assertTrue(any("Historiken" in line for line in lines))
        refused = notify.summary_lines({"found": False, "message": "Ofullständig omgång"})
        self.assertEqual(refused, ["Ofullständig omgång"])


if __name__ == "__main__":
    unittest.main()
