#!/usr/bin/env python3
"""Skicka förslaget till Telegram och Slack.

Bara standardbiblioteket. Hemligheter läses från miljövariabler och skrivs
aldrig till disk eller logg:

  TELEGRAM_BOT_TOKEN   token från @BotFather
  TELEGRAM_CHAT_ID     chatt- eller kanal-id
  SLACK_WEBHOOK_URL    Incoming Webhook (enklast), eller
  SLACK_BOT_TOKEN + SLACK_CHANNEL   för chat.postMessage

Fristående:
  python scripts/notify.py --from-json data/live/suggested_rows.json --telegram --slack
  python scripts/notify.py --test --telegram

Notifieringen innehåller bara förslaget. Inga spel läggs.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

TELEGRAM_API = "https://api.telegram.org"
SLACK_POST_MESSAGE = "https://slack.com/api/chat.postMessage"
TELEGRAM_LIMIT = 4000  # API-gränsen är 4096 tecken
SLACK_TEXT_LIMIT = 3000  # per textblock
TIMEOUT_S = 15


@dataclass(frozen=True)
class SendResult:
    channel: str
    ok: bool
    detail: str


def _post(url: str, payload: dict, headers: dict | None = None, opener=None) -> tuple[int, str]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8", **(headers or {})},
        method="POST",
    )
    open_fn = opener or urllib.request.urlopen
    with open_fn(request, timeout=TIMEOUT_S) as response:
        return response.status, response.read().decode("utf-8", errors="replace")


def _redact(text: str, *secrets: str | None) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


def _chunks(text: str, limit: int) -> list[str]:
    """Dela på radbrytningar så ingen del blir längre än limit."""
    parts: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if current:
                parts.append(current)
                current = ""
            parts.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            parts.append(current)
            current = ""
        current += line
    if current:
        parts.append(current)
    return parts or [""]


def _html_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------- meddelandetext ----------


def _pct(value) -> str:
    try:
        return f"{100 * float(value):.0f}%"
    except (TypeError, ValueError):
        return "–"


def summary_lines(payload: dict, *, max_legs: int = 8) -> list[str]:
    """Kort sammanfattning ur suggested_rows.json."""
    if not payload.get("found"):
        message = payload.get("message") or "Ingen spelbar omgång hittades."
        return [message]
    lines = [
        f"{payload.get('game_type')} {payload.get('date')} · {payload.get('track_name') or ''}".strip(),
    ]
    lines.append(f"Enkelrad: {payload.get('enkelrad')}")
    system = payload.get("system") or {}
    if system.get("notation"):
        cost = system.get("cost_sek")
        cost_s = f" · {cost:.2f} kr" if isinstance(cost, (int, float)) else ""
        lines.append(f"System: {system['notation']} ({system.get('n_rows')} rader{cost_s})")
    elif payload.get("system_notation"):
        lines.append(f"System: {payload['system_notation']} ({payload.get('n_system_rows')} rader)")
    spikes = payload.get("spikes") or []
    if spikes:
        lines.append("Spikar:")
        for spike in spikes[:max_legs]:
            lines.append(
                f"  Avd {spike['leg']} #{spike['start_number']} {spike['horse_name']} "
                f"– {_pct(spike.get('p'))} (spelat {_pct(spike.get('pool_share'))})"
            )
    values = payload.get("value_horses") or []
    if values:
        lines.append("Value:")
        for horse in values[:5]:
            lines.append(
                f"  Avd {horse['leg']} #{horse['start_number']} {horse['horse_name']} "
                f"– {_pct(horse.get('p'))} mot spelat {_pct(horse.get('pool_share'))}"
            )
    if payload.get("atg_url"):
        lines.append(payload["atg_url"])
    warnings = payload.get("warnings") or []
    for warning in warnings[:3]:
        lines.append(f"⚠ {warning}")
    lines.append("Personlig analys, inte speltips. Inga spel läggs automatiskt.")
    return lines


# ---------- kanaler ----------


def send_telegram(
    text: str,
    *,
    token: str | None = None,
    chat_id: str | None = None,
    opener=None,
) -> SendResult:
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return SendResult("telegram", False, "TELEGRAM_BOT_TOKEN och TELEGRAM_CHAT_ID saknas.")
    url = f"{TELEGRAM_API}/bot{token}/sendMessage"
    try:
        for part in _chunks(text, TELEGRAM_LIMIT):
            status, body = _post(
                url,
                {
                    "chat_id": chat_id,
                    "text": f"<pre>{_html_escape(part)}</pre>",
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
                opener=opener,
            )
            data = json.loads(body or "{}")
            if status != 200 or not data.get("ok"):
                return SendResult("telegram", False, _redact(f"HTTP {status}: {body[:200]}", token))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return SendResult("telegram", False, _redact(f"Fel: {exc}", token))
    return SendResult("telegram", True, "skickat")


def send_telegram_document(
    path: Path,
    *,
    caption: str = "",
    token: str | None = None,
    chat_id: str | None = None,
    opener=None,
) -> SendResult:
    """Skicka en fil (t.ex. ATG-XML) med sendDocument, multipart utan beroenden."""
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return SendResult("telegram", False, "TELEGRAM_BOT_TOKEN och TELEGRAM_CHAT_ID saknas.")
    boundary = "trav-mvp-boundary-7f3a"
    data = Path(path).read_bytes()
    parts = []
    for name, value in (("chat_id", str(chat_id)), ("caption", caption[:1000])):
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    parts.append(
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; "
            f"filename=\"{Path(path).name}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
        ).encode()
        + data
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    request = urllib.request.Request(
        f"{TELEGRAM_API}/bot{token}/sendDocument",
        data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with (opener or urllib.request.urlopen)(request, timeout=TIMEOUT_S) as response:
            body = response.read().decode("utf-8", errors="replace")
            ok = response.status == 200 and json.loads(body or "{}").get("ok")
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return SendResult("telegram", False, _redact(f"Fel: {exc}", token))
    return SendResult("telegram", bool(ok), "fil skickad" if ok else _redact(body[:200], token))


def send_slack(
    text: str,
    *,
    webhook_url: str | None = None,
    bot_token: str | None = None,
    channel: str | None = None,
    opener=None,
) -> SendResult:
    webhook_url = webhook_url or os.environ.get("SLACK_WEBHOOK_URL")
    bot_token = bot_token or os.environ.get("SLACK_BOT_TOKEN")
    channel = channel or os.environ.get("SLACK_CHANNEL")
    if not webhook_url and not (bot_token and channel):
        return SendResult(
            "slack", False, "SLACK_WEBHOOK_URL, eller SLACK_BOT_TOKEN och SLACK_CHANNEL, saknas."
        )
    blocks = [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"```{part}```"}}
        for part in _chunks(text, SLACK_TEXT_LIMIT - 6)
    ]
    first_line = text.splitlines()[0] if text else "Trav MVP"
    payload: dict = {"text": first_line, "blocks": blocks[:50]}
    try:
        if webhook_url:
            status, body = _post(webhook_url, payload, opener=opener)
            if status != 200 or body.strip() not in {"ok", ""}:
                return SendResult("slack", False, _redact(f"HTTP {status}: {body[:200]}", webhook_url))
        else:
            payload["channel"] = channel
            status, body = _post(
                SLACK_POST_MESSAGE,
                payload,
                headers={"Authorization": f"Bearer {bot_token}"},
                opener=opener,
            )
            data = json.loads(body or "{}")
            if status != 200 or not data.get("ok"):
                return SendResult(
                    "slack", False, _redact(f"HTTP {status}: {data.get('error') or body[:200]}", bot_token)
                )
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return SendResult("slack", False, _redact(f"Fel: {exc}", webhook_url, bot_token))
    return SendResult("slack", True, "skickat")


def notify(
    text: str, *, telegram: bool, slack: bool, attachment: Path | None = None, opener=None
) -> list[SendResult]:
    results = []
    if telegram:
        results.append(send_telegram(text, opener=opener))
        if attachment and Path(attachment).exists() and results[-1].ok:
            results.append(
                send_telegram_document(attachment, caption="ATG-fil för Filinlämning", opener=opener)
            )
    if slack:
        results.append(send_slack(text, opener=opener))
    return results


def configured_channels() -> dict[str, bool]:
    return {
        "telegram": bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")),
        "slack": bool(
            os.environ.get("SLACK_WEBHOOK_URL")
            or (os.environ.get("SLACK_BOT_TOKEN") and os.environ.get("SLACK_CHANNEL"))
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Skicka förslaget till Telegram/Slack.")
    parser.add_argument("--from-json", type=Path, default=None, help="suggested_rows.json att skicka.")
    parser.add_argument("--test", action="store_true", help="Skicka ett testmeddelande.")
    parser.add_argument("--telegram", action="store_true")
    parser.add_argument("--slack", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Skriv meddelandet, skicka inget.")
    args = parser.parse_args(argv)
    if args.dry_run:
        if args.from_json:
            print("\n".join(summary_lines(json.loads(args.from_json.read_text(encoding="utf-8")))))
        else:
            print("Trav MVP: testmeddelande.")
        return 0
    if not args.telegram and not args.slack:
        configured = configured_channels()
        args.telegram, args.slack = configured["telegram"], configured["slack"]
    if not args.telegram and not args.slack:
        print("Ingen kanal vald eller konfigurerad. Sätt miljövariablerna, se README.", file=sys.stderr)
        return 2
    if args.test:
        text = "Trav MVP: testmeddelande. Notifieringen fungerar."
    elif args.from_json:
        payload = json.loads(args.from_json.read_text(encoding="utf-8"))
        text = "\n".join(summary_lines(payload))
    else:
        print("Ange --from-json eller --test.", file=sys.stderr)
        return 2
    failed = False
    for result in notify(text, telegram=args.telegram, slack=args.slack):
        print(f"{result.channel}: {'ok' if result.ok else 'FEL'} – {result.detail}")
        failed = failed or not result.ok
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
