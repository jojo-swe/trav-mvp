#!/usr/bin/env python3
"""Slack-slashkommando: /tips V85 100 i Slack ger förslaget i kanalen.

Slack anropar en publik HTTPS-adress. Kör servern bakom en tunnel
(cloudflared, ngrok) eller på en server, och peka Slack-appens
slashkommando på https://<din-adress>/slack/command.

  export SLACK_SIGNING_SECRET=...   # Slack-appen → Basic Information
  python scripts/slack_bot.py --port 3000

Varje anrop verifieras med Slacks signatur (HMAC-SHA256, max 5 min gammal).
Svaret postas till Slacks response_url när analysen är klar. Inga spel läggs.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import notify as notifier  # noqa: E402
from telegram_bot import HELP, parse_race_args, parse_tips_args, run_race, run_tips  # noqa: E402

MAX_AGE_S = 300
_lock = threading.Lock()  # en analys åt gången


def verify_signature(secret: str, timestamp: str, body: bytes, signature: str, now: float | None = None) -> bool:
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs((now or time.time()) - ts) > MAX_AGE_S:
        return False
    base = b"v0:" + str(ts).encode() + b":" + body
    expected = "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def _respond_later(response_url: str, text: str) -> None:
    words = text.split()
    if words and words[0].lower() == "lopp":
        race, bet, budget, _error = parse_race_args(words[1:])
        lines, _xml = run_race(race, bet, budget)
    else:
        lines, _xml = run_tips(*_args(text))
    body = "\n".join(lines)
    payload = {"response_type": "in_channel", "text": body.splitlines()[0] if body else "Trav MVP",
               "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": f"```{body[:2900]}```"}}]}
    notifier._post(response_url, payload)


def _args(text: str):
    game_type, budget, mode, _error = parse_tips_args(text.split())
    return game_type, budget, mode


class Handler(BaseHTTPRequestHandler):
    server_version = "trav-mvp-slack/1"

    def log_message(self, fmt, *args):  # inga tokens eller kroppar i loggen
        sys.stderr.write("%s %s\n" % (self.command, self.path))

    def _reply(self, status: int, payload: dict | str) -> None:
        body = payload if isinstance(payload, str) else json.dumps(payload)
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json" if not isinstance(payload, str) else "text/plain")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._reply(200, "ok") if self.path == "/healthz" else self._reply(404, "not found")

    def do_POST(self):
        if self.path != "/slack/command":
            self._reply(404, "not found")
            return
        length = min(int(self.headers.get("Content-Length") or 0), 64_000)
        body = self.rfile.read(length)
        secret = os.environ.get("SLACK_SIGNING_SECRET", "")
        if not secret or not verify_signature(
            secret,
            self.headers.get("X-Slack-Request-Timestamp", ""),
            body,
            self.headers.get("X-Slack-Signature", ""),
        ):
            self._reply(401, "invalid signature")
            return
        form = {k: v[0] for k, v in urllib.parse.parse_qs(body.decode("utf-8")).items()}
        text = form.get("text", "").strip()
        if text.lower() in ("", "hjalp", "help"):
            self._reply(200, {"response_type": "ephemeral", "text": HELP.replace("/tips", form.get("command", "/tips"))})
            return
        words = text.split()
        if words and words[0].lower() == "lopp":
            error = parse_race_args(words[1:])[3]
        else:
            error = parse_tips_args(words)[3]
        if error:
            self._reply(200, {"response_type": "ephemeral", "text": error})
            return
        if not _lock.acquire(blocking=False):
            self._reply(200, {"response_type": "ephemeral", "text": "En analys pågår redan. Försök om en minut."})
            return

        def work():
            try:
                _respond_later(form.get("response_url", ""), text)
            except Exception as exc:  # svara alltid något
                try:
                    notifier._post(form.get("response_url", ""), {"response_type": "ephemeral", "text": f"Fel: {exc}"})
                except Exception:
                    pass
            finally:
                _lock.release()

        threading.Thread(target=work, daemon=True).start()
        self._reply(200, {"response_type": "ephemeral", "text": "Analyserar… svaret kommer i kanalen."})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Slack-slashkommando för Trav MVP.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 3000)))
    args = parser.parse_args(argv)
    if not os.environ.get("SLACK_SIGNING_SECRET"):
        print("Sätt SLACK_SIGNING_SECRET.", file=sys.stderr)
        return 2
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Slack-slashkommando lyssnar på port {args.port} (/slack/command, /healthz).")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
