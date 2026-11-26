"""Råarkivet: sökvägar, sparande och ombyggnad utan nät."""
from __future__ import annotations

import gzip
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_atg_sample as f  # noqa: E402


class RawPathTest(unittest.TestCase):
    def setUp(self):
        self.raw = Path("/x/raw")
        patcher = patch.object(f, "RAW_DIR", self.raw)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_layout(self):
        now = datetime(2026, 11, 7, 9, 30, 0)
        cases = {
            "calendar/day/2026-11-07": "calendar/2026/11/2026-11-07.json.gz",
            "races/2026-11-07_9_5": "races/2026/11/2026-11-07_9_5.json.gz",
            "races/2026-11-07_9_5/start/3": "starts/2026/11/2026-11-07_9_5_3.json.gz",
            "games/V85_2026-11-07_9_5": "games/2026/11/V85_2026-11-07_9_5/20261107T093000Z.json.gz",
            "horses/771801": "horses/771801.json.gz",
            "something/else": "other/something_else.json.gz",
        }
        for rel, expected in cases.items():
            self.assertEqual(f.raw_path(rel, now=now), self.raw / expected, rel)

    def test_no_path_traversal(self):
        path = f.raw_path("horses/../../etc")
        self.assertTrue(str(path).startswith(str(self.raw)))
        self.assertNotIn("..", str(path))


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        for name, value in {
            "RAW_DIR": self.tmp / "raw",
            "HISTORY_DIR": self.tmp / "history",
            "HISTORY_JSONL": self.tmp / "history" / "starters.jsonl",
            "DONE_RACES": self.tmp / "history" / "done_races.txt",
            "SEEN_HORSES": self.tmp / "history" / "seen_horses.txt",
            "HISTORY_CSV": self.tmp / "atg_starters.csv",
        }.items():
            patcher = patch.object(f, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_archive_writes_gzip_and_can_be_disabled(self):
        body = json.dumps({"id": "2026-11-07_9_5"}).encode()
        f.archive_raw("races/2026-11-07_9_5", body)
        path = self.tmp / "raw/races/2026/11/2026-11-07_9_5.json.gz"
        self.assertEqual(gzip.decompress(path.read_bytes()), body)
        with patch.dict("os.environ", {"TRAV_RAW_ARCHIVE": "0"}):
            f.archive_raw("races/2026-11-08_9_5", body)
        self.assertFalse((self.tmp / "raw/races/2026/11/2026-11-08_9_5.json.gz").exists())

    def test_archive_drops_owner_breeder_and_birth(self):
        payload = {
            "id": "2026-11-07_9_5",
            "horse": {
                "name": "A",
                "owner": {"id": 1, "name": "Org AB"},
                "breeder": {"id": 2, "name": "Team HB", "location": "Ort"},
                "trainer": {"firstName": "Ada", "lastName": "L", "birth": 1954},
            },
            "driver": {"firstName": "Bo", "lastName": "K", "birth": 1977},
        }
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        f.archive_raw("races/2026-11-07_9_5", body)
        path = self.tmp / "raw/races/2026/11/2026-11-07_9_5.json.gz"
        stored = json.loads(gzip.decompress(path.read_bytes()))
        self.assertEqual(stored["horse"]["trainer"]["firstName"], "Ada")
        self.assertEqual(stored["horse"]["trainer"]["lastName"], "L")
        self.assertEqual(stored["driver"]["firstName"], "Bo")
        self.assertNotIn("owner", stored["horse"])
        self.assertNotIn("breeder", stored["horse"])
        self.assertNotIn("birth", stored["horse"]["trainer"])
        self.assertNotIn("birth", stored["driver"])

    def test_get_archives_successful_responses(self):
        body = b'{"ok": true}'

        class Resp:
            status = 200

            def read(self):
                return body

        class Conn:
            def request(self, *a, **k):
                pass

            def getresponse(self):
                return Resp()

        with patch.object(f, "_connection", return_value=Conn()), patch.object(f, "SLEEP_S", 0):
            self.assertEqual(f.get("horses/123"), {"ok": True})
        self.assertTrue((self.tmp / "raw/horses/123.json.gz").exists())

    def test_rebuild_from_raw_without_network(self):
        race = json.loads((ROOT / "data" / "race_2025-10-25_7_3.json").read_text())
        race_id = str(race.get("id") or "2025-10-25_7_3")
        f.archive_raw(f"races/{race_id}", json.dumps(race).encode())
        with patch.object(f, "get", side_effect=AssertionError("inget nätanrop")):
            added = f.rebuild_from_raw()
        self.assertGreater(added, 4)
        self.assertTrue(f.HISTORY_CSV.exists())
        self.assertEqual(f.rebuild_from_raw(), 0)  # redan inläst


if __name__ == "__main__":
    unittest.main()
