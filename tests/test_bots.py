"""Telegram-botens kommandotolkning och Slack-signaturen."""
from __future__ import annotations

import hashlib
import hmac
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import slack_bot  # noqa: E402
import telegram_bot  # noqa: E402


class TelegramTest(unittest.TestCase):
    def test_parse_command(self):
        self.assertEqual(telegram_bot.parse_command("/tips@MinBot V85 100"), ("tips", ["V85", "100"]))
        self.assertEqual(telegram_bot.parse_command("hej"), ("", []))

    def test_parse_tips_args_any_order(self):
        self.assertEqual(telegram_bot.parse_tips_args(["150", "value", "v75"]), ("V75", 150.0, "value", None))
        self.assertEqual(telegram_bot.parse_tips_args([]), (None, None, "prob", None))
        self.assertIsNotNone(telegram_bot.parse_tips_args(["banan"])[3])
        self.assertIsNotNone(telegram_bot.parse_tips_args(["1"])[3])

    def test_parse_race_args(self):
        self.assertEqual(telegram_bot.parse_race_args(["5", "trio", "60"]), (5, "TRIO", 60.0, None))
        self.assertEqual(telegram_bot.parse_race_args(["komb", "3"])[:2], (3, "KOMB"))
        self.assertIsNotNone(telegram_bot.parse_race_args(["trio"])[3])

    def test_unknown_chat_gets_no_tips(self):
        with (
            patch.dict("os.environ", {"TELEGRAM_ALLOWED_CHAT_IDS": "1"}, clear=False),
            patch("telegram_bot.notifier.send_telegram") as send,
            patch("telegram_bot.run_tips") as run,
        ):
            telegram_bot.handle("t", "999", "/tips V85")
            run.assert_not_called()
            send.assert_not_called()
            telegram_bot.handle("t", "999", "/id")
            send.assert_called_once()


class SlackTest(unittest.TestCase):
    def test_signature(self):
        body = b"command=%2Ftips&text=V85+100"
        sig = "v0=" + hmac.new(b"hemligt", b"v0:1000:" + body, hashlib.sha256).hexdigest()
        self.assertTrue(slack_bot.verify_signature("hemligt", "1000", body, sig, now=1100))
        self.assertFalse(slack_bot.verify_signature("hemligt", "1000", body, sig, now=1000 + 301))
        self.assertFalse(slack_bot.verify_signature("annat", "1000", body, sig, now=1100))
        self.assertFalse(slack_bot.verify_signature("hemligt", "x", body, sig, now=1100))


if __name__ == "__main__":
    unittest.main()
