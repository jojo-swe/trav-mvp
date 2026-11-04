#!/usr/bin/env python3
"""Telegram-bot: skriv /tips V85 100 och få förslaget och ATG-filen.

Kör (long polling, inget publikt API behövs):
  export TELEGRAM_BOT_TOKEN=...            # från @BotFather
  export TELEGRAM_ALLOWED_CHAT_IDS=123,456 # bara dessa chattar får svar
  python scripts/telegram_bot.py

Kommandon:
  /tips [spel] [budget] [prob|value]   t.ex. /tips V85 150 value
  /id                                  visar chattens id (för ALLOWED-listan)
  /hjalp                               hjälptext

Boten lägger aldrig spel. Den kör samma analys som predict_live.py och
skickar text plus XML-fil att ladda upp på atg.se själv.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import notify as notifier  # noqa: E402
from fetch_atg_sample import GAME_TYPES, LIVE_DIR, normalize_game_type  # noqa: E402

API = "https://api.telegram.org"
POLL_TIMEOUT_S = 50
HELP = (
    "Trav MVP\n"
    "/tips [spel] [budget] [prob|value] – t.ex. /tips V85 150\n"
    "/lopp <nr> [vinnare|plats|tvilling|komb|trio|top7] [budget] – t.ex. /lopp 5 trio 60\n"
    "/id – visa chattens id\n"
    "Spel: " + ", ".join(GAME_TYPES) + "\n"
    "Personlig analys, inte speltips. Inga spel läggs automatiskt."
)


def parse_command(text: str) -> tuple[str, list[str]]:
    """'/tips@MinBot V85 100' → ('tips', ['V85', '100'])."""
    parts = (text or "").strip().split()
    if not parts or not parts[0].startswith("/"):
        return "", []
    command = parts[0][1:].split("@", 1)[0].lower()
    return command, parts[1:]


def parse_tips_args(args: list[str]) -> tuple[str | None, float | None, str, str | None]:
    """Returnerar (spel, budget, mode, fel). Ordningen på argumenten är fri."""
    game_type, budget, mode = None, None, "prob"
    for arg in args:
        low = arg.lower()
        if low in ("prob", "value"):
            mode = low
        elif normalize_game_type(arg):
            game_type = normalize_game_type(arg)
        else:
            try:
                budget = float(arg.replace(",", ".").rstrip("kr"))
            except ValueError:
                return None, None, mode, f"Förstår inte '{arg}'."
            if not (5 <= budget <= 20000):
                return None, None, mode, "Budget ska vara 5–20000 kr."
    return game_type, budget, mode, None


def parse_race_args(args: list[str]) -> tuple[int | None, str, float | None, str | None]:
    """'/lopp 5 trio 60' → (5, 'TRIO', 60.0, None). Spelform 'alla' om den saknas."""
    import single_race

    race, bet, budget = None, "alla", None
    for arg in args:
        if single_race.normalize_bet_type(arg):
            bet = single_race.normalize_bet_type(arg)
        elif arg.isdigit() and race is None and 1 <= int(arg) <= 15:
            race = int(arg)
        else:
            try:
                budget = float(arg.replace(",", ".").rstrip("kr"))
            except ValueError:
                return None, bet, None, f"Förstår inte '{arg}'."
    if race is None:
        return None, bet, budget, "Ange loppnummer, t.ex. /lopp 5 trio."
    return race, bet, budget, None


def run_race(race: int, bet: str, budget: float | None) -> tuple[list[str], Path | None]:
    import predict_race
    import single_race

    latest = LIVE_DIR / "race_latest.json"
    latest.unlink(missing_ok=True)
    argv = ["--race", str(race), "--bet", bet] + (["--budget", str(budget)] if budget else [])
    code = predict_race.main(argv)
    if code != 0 or not latest.exists():
        return [f"Ingen analys för lopp {race} (kod {code})."], None
    data = json.loads(latest.read_text(encoding="utf-8"))
    lines = [f"{data['track_name']} lopp {data['race_number']} {data['date']}"]
    for tips in data["tips"].values():
        if not tips.get("error"):
            lines.extend(single_race.render(tips))
    files = list((data.get("files") or {}).values())
    return lines, (Path(files[0]) if files else None)


def allowed_chats() -> set[str]:
    raw = os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS") or os.environ.get("TELEGRAM_CHAT_ID") or ""
    return {part.strip() for part in raw.split(",") if part.strip()}


def _api(token: str, method: str, params: dict) -> dict:
    data = urllib.parse.urlencode(params).encode()
    request = urllib.request.Request(f"{API}/bot{token}/{method}", data=data, method="POST")
    with urllib.request.urlopen(request, timeout=POLL_TIMEOUT_S + 10) as response:
        return json.loads(response.read().decode("utf-8"))


def run_tips(game_type: str | None, budget: float | None, mode: str) -> tuple[list[str], Path | None]:
    """Kör predict_live och returnera sammanfattning + ATG-fil."""
    import predict_live

    argv = ["--mode", mode]
    if game_type:
        argv += ["--game-type", game_type]
    if budget:
        argv += ["--budget", str(budget)]
    payload_path = LIVE_DIR / "suggested_rows.json"
    # En misslyckad körning skriver ingen ny fil. Ta bort den gamla först så
    # att förra omgångens tips aldrig skickas som nya.
    payload_path.unlink(missing_ok=True)
    code = predict_live.main(argv)
    if not payload_path.exists():
        return [f"Ingen analys (kod {code}). Kontrollera att ATG svarar och att historiken finns."], None
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    if code not in (0, 3, 4):
        return [f"Analysen misslyckades (kod {code})."], None
    lines = notifier.summary_lines(payload)
    xml = ((payload.get("exports") or {}).get("files") or {}).get("atg_xml")
    return lines, (Path(xml) if xml and payload.get("found") else None)


def handle(token: str, chat_id: str, text: str) -> None:
    command, args = parse_command(text)
    if command == "id":
        notifier.send_telegram(f"Chattens id: {chat_id}", token=token, chat_id=chat_id)
        return
    if chat_id not in allowed_chats():
        return  # tyst för okända chattar
    if command in ("start", "hjalp", "help"):
        notifier.send_telegram(HELP, token=token, chat_id=chat_id)
    elif command == "lopp":
        race, bet, budget, error = parse_race_args(args)
        if error:
            notifier.send_telegram(error, token=token, chat_id=chat_id)
            return
        notifier.send_telegram("Analyserar loppet…", token=token, chat_id=chat_id)
        try:
            lines, xml = run_race(race, bet, budget)
        except Exception as exc:
            traceback.print_exc()
            notifier.send_telegram(f"Fel: {exc}", token=token, chat_id=chat_id)
            return
        notifier.send_telegram("\n".join(lines), token=token, chat_id=chat_id)
        if xml and xml.exists():
            notifier.send_telegram_document(xml, caption="ATG-fil", token=token, chat_id=chat_id)
    elif command == "tips":
        game_type, budget, mode, error = parse_tips_args(args)
        if error:
            notifier.send_telegram(error + "\n\n" + HELP, token=token, chat_id=chat_id)
            return
        notifier.send_telegram("Analyserar… (tar upp till en minut)", token=token, chat_id=chat_id)
        try:
            lines, xml = run_tips(game_type, budget, mode)
        except Exception as exc:  # boten ska överleva alla fel
            traceback.print_exc()
            notifier.send_telegram(f"Fel: {exc}", token=token, chat_id=chat_id)
            return
        notifier.send_telegram("\n".join(lines), token=token, chat_id=chat_id)
        if xml and xml.exists():
            notifier.send_telegram_document(
                xml, caption="Ladda upp på atg.se/spel/reducerat → lämna fil", token=token, chat_id=chat_id
            )


def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        print("Sätt TELEGRAM_BOT_TOKEN.", file=sys.stderr)
        return 2
    if not allowed_chats():
        print("Varning: TELEGRAM_ALLOWED_CHAT_IDS saknas. Bara /id besvaras.", file=sys.stderr)
    offset = 0
    print("Telegram-boten lyssnar. Ctrl+C avslutar.")
    while True:
        try:
            data = _api(token, "getUpdates", {"timeout": POLL_TIMEOUT_S, "offset": offset})
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            print(f"getUpdates misslyckades: {type(exc).__name__}. Försöker igen om 10 s.", file=sys.stderr)
            time.sleep(10)
            continue
        for update in data.get("result", []):
            offset = max(offset, int(update.get("update_id", 0)) + 1)
            message = update.get("message") or update.get("channel_post") or {}
            text = message.get("text") or ""
            chat_id = str((message.get("chat") or {}).get("id") or "")
            if chat_id and text.startswith("/"):
                handle(token, chat_id, text)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
