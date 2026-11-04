"""Parsern ska ge samma marknadsfält som det sparade stickprovet."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from fetch_atg_sample import (  # noqa: E402
    EXIT_GALLOP,
    EXIT_INCOMPLETE,
    GAME_TYPES,
    DiscoverResult,
    VGameHit,
    apply_history,
    assess_card,
    combo_odds_table,
    pool_key_for,
    rows_from_game,
    rows_from_race,
    swedish_result_race_ids,
)
from predict_live import build_suggestion, main  # noqa: E402


class RowsFromGameTest(unittest.TestCase):
    def test_matches_sample_csv_for_saved_v85(self):
        game = json.loads((ROOT / "data" / "game_V85_2025-10-25.json").read_text())
        rows = rows_from_game(game, "V85", require_results=True)
        self.assertGreaterEqual(len(rows), 50)
        parsed = pd.DataFrame(rows)
        sample = pd.read_csv(ROOT / "data" / "atg_starters_sample.csv")
        sample = sample[sample["game_id"] == "V85_2025-10-25_7_3"]
        self.assertFalse(sample.empty)
        merged = sample.merge(
            parsed,
            on=["race_id", "start_number"],
            suffixes=("_csv", "_api"),
        )
        self.assertEqual(len(merged), len(sample))
        # Stickprovet byggdes när galopperade/diskade hästar slängdes. Fältstorlek
        # och normaliserad marknad skiljer sig därför i lopp med diskningar.
        for column in (
            "horse_name",
            "final_odds",
            "won",
            "place",
            "life_win_pct",
            "trainer_win_pct_ytd",
            "driver_win_pct_ytd",
        ):
            left = merged[f"{column}_csv"]
            right = pd.to_numeric(merged[f"{column}_api"], errors="coerce")
            if column == "horse_name":
                self.assertTrue((merged["horse_name_csv"] == merged["horse_name_api"]).all())
                continue
            if column in {"won", "place", "field_size"}:
                self.assertTrue((left.astype(int) == right.astype(int)).all(), column)
                continue
            self.assertTrue(
                (left - right).abs().max() < 1e-5,
                f"{column} max diff {(left - right).abs().max()}",
            )
        extra = parsed.groupby("race_id").size() - sample.groupby("race_id").size()
        dq = parsed[parsed["disqualified"] == 1].groupby("race_id").size()
        self.assertTrue((extra.reindex(dq.index) == dq).all())
        sums = parsed.groupby("race_id")["market_implied_prob"].sum()
        self.assertTrue(((sums - 1.0).abs() < 1e-3).all())
        favourite = parsed[(parsed["race_id"] == "2025-10-25_7_7") & (parsed["start_number"] == 11)]
        self.assertEqual(len(favourite), 1)
        self.assertEqual(int(favourite["won"].iloc[0]), 0)
        self.assertEqual(int(favourite["place"].iloc[0]), 0)
        self.assertEqual(int(favourite["galloped"].iloc[0]), 1)
        self.assertFalse(
            (parsed["market_share_pool"] - parsed["market_implied_prob"]).abs().max() < 1e-6,
            "poolandelen får inte vara en kopia av vinnaroddsen",
        )
        laredo = parsed[parsed["horse_name"] == "Laredo Boko"]
        self.assertEqual(len(laredo), 1)
        self.assertAlmostEqual(float(laredo["market_share_pool"].iloc[0]), 29 / 10000)
        self.assertEqual(int(laredo["market_share_missing"].iloc[0]), 0)


class HistoryTest(unittest.TestCase):
    def test_trainer_change_and_distance_form_from_prior_starts(self):
        rows = [
            {
                "date": "2025-10-25",
                "horse_id": 10,
                "trainer_id": 1,
                "distance_class": "medium",
                "place": 2,
                "distance": 2140,
                "final_odds": 4.0,
                "distance_form": 1.0,
            },
            {
                "date": "2025-11-01",
                "horse_id": 10,
                "trainer_id": 2,
                "distance_class": "medium",
                "place": 1,
                "distance": 2140,
                "final_odds": 3.0,
                "distance_form": None,
            },
        ]
        apply_history(rows)
        self.assertEqual(rows[0]["trainer_change"], 0)
        self.assertEqual(rows[1]["trainer_change"], 1)
        self.assertAlmostEqual(rows[1]["distance_form"], 0.5)
        self.assertEqual(rows[1]["distance_starts_prior"], 1)
        self.assertEqual(rows[1]["prior_starts"], 1)
        self.assertEqual(rows[1]["distance_form_source"], "starts")

    def test_same_day_race_number_orders_history(self):
        rows = [
            {
                "date": "2025-01-01",
                "race_id": "2025-01-01_5_10",
                "horse_id": 10,
                "trainer_id": 2,
                "distance_class": "medium",
                "place": 1,
                "distance": 2140,
            },
            {
                "date": "2025-01-01",
                "race_id": "2025-01-01_5_6",
                "horse_id": 10,
                "trainer_id": 1,
                "distance_class": "medium",
                "place": 3,
                "distance": 2140,
            },
        ]
        apply_history(rows)
        later = next(row for row in rows if row["race_id"].endswith("_10"))
        earlier = next(row for row in rows if row["race_id"].endswith("_6"))
        self.assertEqual(earlier["prior_starts"], 0)
        self.assertEqual(later["trainer_change"], 1)
        self.assertEqual(later["prior_starts"], 1)
        self.assertAlmostEqual(later["distance_form"], round(1 / 3, 4))


class RaceRowsTest(unittest.TestCase):
    def test_decimal_final_odds_and_swedish_filter(self):
        race = {
            "id": "2025-10-25_7_3",
            "date": "2025-10-25",
            "name": "Testlopp",
            "distance": 2140,
            "startMethod": "auto",
            "sport": "trot",
            "status": "results",
            "track": {"id": 7, "name": "Jägersro", "countryCode": "SE", "condition": "light"},
            "starts": [
                _start(1, 1, "A", 2.0),
                _start(2, 2, "B", 4.0),
                _start(3, 3, "C", 4.0),
                _start(4, 4, "D", 8.0),
                _start(5, 5, "E", 8.0),
            ],
        }
        rows = rows_from_race(race)
        self.assertEqual(len(rows), 5)
        self.assertAlmostEqual(rows[0]["final_odds"], 2.0)
        self.assertAlmostEqual(sum(row["market_implied_prob"] for row in rows), 1.0, places=5)
        self.assertEqual(rows[0]["game_type"], "race")
        calendar = {
            "tracks": [
                {
                    "countryCode": "SE",
                    "sport": "trot",
                    "races": [
                        {"id": "2025-10-25_7_1", "status": "results"},
                        {"id": "2025-10-25_7_2", "status": "upcoming"},
                    ],
                },
                {
                    "countryCode": "NO",
                    "sport": "trot",
                    "races": [{"id": "2025-10-25_99_1", "status": "results"}],
                },
                {
                    "countryCode": "SE",
                    "sport": "gallop",
                    "races": [{"id": "2025-10-25_40_1", "status": "results"}],
                },
            ]
        }
        self.assertEqual(swedish_result_race_ids(calendar), ["2025-10-25_7_1"])


class SuggestionTest(unittest.TestCase):
    def test_system_garderar_bara_tydlig_value(self):
        scored = pd.DataFrame(
            [
                _starter(1, 1, "A", 0.40, 0.50),
                _starter(1, 2, "B", 0.20, 0.10),
                _starter(1, 3, "C", 0.05, 0.20),
                _starter(2, 4, "D", 0.30, 0.30),
                _starter(2, 5, "E", 0.15, 0.20),
            ]
        )
        suggestion = build_suggestion(scored)
        self.assertEqual(suggestion["enkelrad"], "1:1-2:4")
        # B has value 2.0 vs A's 0.8, so leg 1 is garderad. Leg 2 is a single.
        self.assertEqual(suggestion["system_notation"], "1:1/2-2:4")
        self.assertEqual(suggestion["n_system_rows"], 2)
        self.assertEqual(suggestion["legs"][0]["reserves"][0]["horse_name"], "B")


def _start(number, place, name, odds):
    return {
        "number": number,
        "postPosition": number,
        "horse": {
            "id": 1000 + number,
            "name": name,
            "age": 5,
            "sex": "gelding",
            "trainer": {"id": 50 + number, "firstName": "T", "lastName": name},
            "statistics": {"life": {"starts": 10, "winPercentage": 1000, "placePercentage": 2000}},
        },
        "driver": {"id": 80 + number, "firstName": "K", "lastName": name},
        "result": {"place": place, "finalOdds": odds},
    }


class NoIdAndScaleTest(unittest.TestCase):
    def test_horse_without_id_is_kept_and_has_no_history(self):
        start = _live_start(4, "Voje Lotta", horse_id=None, start_id="2026-10-31_78_6_4")
        game = {"id": "g", "type": "V85", "races": [_race("2026-10-31_78_6", [start, _live_start(2, "Annan", 9)])]}
        rows = rows_from_game(game, "V85", require_results=False)
        voje = next(row for row in rows if row["horse_name"] == "Voje Lotta")
        self.assertEqual(voje["horse_id"], "noid:2026-10-31_78_6_4")
        self.assertEqual(voje["horse_id_fallback"], 1)
        self.assertEqual(voje["leg"], 1)
        apply_history(
            rows,
            extra_events={"noid:2026-10-31_78_6_4": [("2020-01-01", "1", 1609, "short", 1, 2.0, "old", "1")]},
        )
        self.assertEqual(voje["prior_starts"], 0)
        self.assertEqual(voje["trainer_change"], 0)

    def test_bet_distribution_always_divides_by_10000_and_does_not_copy_odds(self):
        starts = [
            _live_start(1, "Fav", 1, odds=200, bet=4000),
            _live_start(2, "Long", 2, odds=5000, bet=40),
            _live_start(3, "NoPool", 3, odds=300, bet=None),
        ]
        game = {"id": "g", "type": "V85", "races": [_race("r", starts)]}
        rows = rows_from_game(game, "V85", require_results=False)
        by_number = {row["start_number"]: row for row in rows}
        self.assertAlmostEqual(by_number[1]["market_share_pool"], 0.4)
        self.assertAlmostEqual(by_number[2]["market_share_pool"], 0.004)
        self.assertIsNone(by_number[3]["market_share_pool"])
        self.assertEqual(by_number[3]["market_share_missing"], 1)
        self.assertNotEqual(by_number[3]["market_share_pool"], by_number[3]["market_implied_prob"])

    def test_pool_key_follows_game_type(self):
        start = _live_start(1, "A", 1, odds=200, bet=1000)
        start["pools"]["V65"] = {"betDistribution": 2500}
        game = {"id": "g", "type": "V65", "races": [_race("r", [start, _live_start(2, "B", 2, odds=400, bet=1000)])]}
        game["races"][0]["starts"][1]["pools"]["V65"] = {"betDistribution": 100}
        rows = rows_from_game(game, "V65", require_results=False)
        first = next(row for row in rows if row["start_number"] == 1)
        second = next(row for row in rows if row["start_number"] == 2)
        self.assertAlmostEqual(first["market_share_pool"], 0.25)
        self.assertAlmostEqual(second["market_share_pool"], 0.01)
        self.assertEqual(pool_key_for("DD"), "dd")
        self.assertEqual(pool_key_for("gs75"), "GS75")
        for name, spec in GAME_TYPES.items():
            self.assertEqual(pool_key_for(name), spec["pool_key"])
            self.assertGreaterEqual(spec["legs"], 2)


class CardAssessmentTest(unittest.TestCase):
    def test_missing_leg_is_an_error_and_main_writes_no_coupon(self):
        races = []
        for leg in range(1, 9):
            if leg == 2:
                starts = [_live_start(1, "Struken", 9, scratched=True)]
            else:
                starts = [
                    _live_start(1, f"H{leg}", 100 + leg),
                    _live_start(2, f"I{leg}", 200 + leg, odds=400, bet=2000),
                ]
            races.append(_race(f"2026-10-31_78_{leg + 4}", starts))
        game = {"id": "V85_2026-10-31_78_5", "status": "bettable", "races": races}
        rows = rows_from_game(game, "V85", require_results=False)
        self.assertNotIn(2, {row["leg"] for row in rows})
        problem = assess_card(game, rows, "V85")
        self.assertFalse(problem["ok"])
        self.assertEqual(problem["code"], EXIT_INCOMPLETE)
        self.assertIn("avdelning 2", problem["message"])
        self.assertIn("Ingen rad skrivs", problem["message"])

        hit = VGameHit(
            game_type="V85",
            game_id=game["id"],
            date="2026-10-31",
            status="bettable",
            start_time="2026-10-31T15:00:00",
            calendar={"games": {}},
        )
        with tempfile.TemporaryDirectory() as tmp:
            live = Path(tmp)
            with (
                patch("predict_live.discover_vgame", return_value=DiscoverResult(hit=hit)),
                patch("predict_live.fetch_game", return_value=game),
                patch("predict_live.LIVE_DIR", live),
            ):
                code = main(["--date", "2026-10-31", "--game-type", "V85", "--no-news"])
            text = (live / "suggested_rows.txt").read_text(encoding="utf-8")
            payload = json.loads((live / "suggested_rows.json").read_text(encoding="utf-8"))
        self.assertEqual(code, EXIT_INCOMPLETE)
        self.assertIn("Ingen rad skrivs", text)
        self.assertIsNone(payload["enkelrad"])
        self.assertNotRegex(text, r"(?m)^\d+:\d+")

    def test_gallop_is_refused_instead_of_an_empty_row(self):
        races = [
            _race(f"g{i}", [_live_start(1, f"H{i}", i), _live_start(2, f"I{i}", 10 + i)], sport="gallop")
            for i in range(1, 6)
        ]
        game = {"id": "V5_2026-10-31_56_4", "races": races}
        rows = rows_from_game(game, "V5", require_results=False)
        self.assertEqual(rows, [])
        problem = assess_card(game, rows, "V5")
        self.assertEqual(problem["kind"], "gallop")
        self.assertEqual(problem["code"], EXIT_GALLOP)
        self.assertIn("galopp", problem["message"])

    def test_dd_combo_odds_are_decimal_and_indexed_by_start_number(self):
        leg1 = [_live_start(3, "A", 1), _live_start(10, "B", 2)]
        leg2 = [_live_start(4, "C", 3), _live_start(10, "D", 4)]
        game = {
            "id": "dd_x",
            "races": [_race("a", leg1), _race("b", leg2)],
            "pools": {"dd": {"comboOdds": [[0, 501], [1200, 250]]}},
        }
        table = combo_odds_table(game, "dd")
        self.assertAlmostEqual(table[(3, 10)], 5.01)
        self.assertAlmostEqual(table[(10, 4)], 12.0)
        self.assertNotIn((3, 4), table)
        rows = rows_from_game(game, "DD", require_results=False)
        self.assertEqual(assess_card(game, rows, "DD")["ok"], True)
        scored = pd.DataFrame(rows)
        scored["model_p"] = 0.2
        scored.loc[(scored["leg"] == 1) & (scored["start_number"] == 3), "model_p"] = 0.7
        scored.loc[(scored["leg"] == 2) & (scored["start_number"] == 10), "model_p"] = 0.8
        scored["model_p_raw"] = scored["model_p"]
        scored["market_p"] = 0.25
        scored["value"] = scored["model_p"] / scored["market_p"]
        suggestion = build_suggestion(scored, combo_odds=table)
        self.assertIn("1:", suggestion["enkelrad"])
        self.assertIn("2:", suggestion["enkelrad"])
        self.assertIsNotNone(suggestion["combo"])
        self.assertGreater(suggestion["combo"]["odds"], 1)


def _race(race_id, starts, sport="trot", status="upcoming"):
    return {
        "id": race_id,
        "date": "2026-10-31",
        "name": race_id,
        "distance": 1609,
        "startMethod": "auto",
        "sport": sport,
        "status": status,
        "track": {"id": 78, "name": "Bjerke", "countryCode": "NO"},
        "starts": starts,
    }


def _live_start(number, name, horse_id=1, odds=200, bet=5000, scratched=False, start_id=None):
    pools = {"vinnare": {"odds": odds}}
    if bet is not None:
        pools["V85"] = {"betDistribution": bet}
    horse = {
        "name": name,
        "age": 6,
        "sex": "gelding",
        "trainer": {"id": 1, "firstName": "T", "lastName": "T"},
        "statistics": {"life": {"starts": 1, "winPercentage": 1000, "placePercentage": 1000}},
    }
    if horse_id is not None:
        horse["id"] = horse_id
    return {
        "id": start_id or f"{number}-{name}",
        "number": number,
        "postPosition": number,
        "scratched": scratched,
        "horse": horse,
        "driver": {"id": 2, "firstName": "K", "lastName": "K"},
        "pools": pools,
    }


def _starter(leg, number, name, model_p, market_p):
    return {
        "leg": leg,
        "race_id": f"r{leg}",
        "race_name": "",
        "track_name": "Solvalla",
        "distance": 2140,
        "start_method": "auto",
        "field_size": 3,
        "start_number": number,
        "horse_name": name,
        "trainer_name": "",
        "trainer_change": 0,
        "distance_form": 0.5,
        "model_p": model_p,
        "market_p": market_p,
        "value": model_p / market_p,
    }


if __name__ == "__main__":
    unittest.main()
