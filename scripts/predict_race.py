#!/usr/bin/env python3
"""Tips för ett enskilt lopp: Vinnare, Plats, Tvilling, Komb, Trio och Top 7.

  python scripts/predict_race.py --bet trio --race 5            # lopp 5 på dagens V-bana
  python scripts/predict_race.py --race-id 2026-11-07_9_5       # alla spelformer
  python scripts/predict_race.py --game-file data/game_V85_2025-10-25.json --race 3 --bet komb

Utan --race väljs nästa lopp som inte är avgjort. Banan är den som har
dagens V75/V85/V86/V64/V65, eller den du anger med --track.
Personlig analys. Inga spel läggs.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
from datetime import date, datetime
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import atg_export  # noqa: E402
import notify as notifier  # noqa: E402
import single_race as sr  # noqa: E402
from fetch_atg_sample import (  # noqa: E402
    HISTORY_CSV,
    LIVE_DIR,
    STOCKHOLM,
    apply_history,
    get,
    history_from_csv,
    rows_from_game,
    stockholm_today,
)

DISCLAIMER = "Personlig analys, inte speltips. Inga spel läggs automatiskt. ATG förbjuder robotspel."
MAIN_GAMES = ("V75", "V85", "V86", "V64", "V65", "GS75", "V5", "V4")
FINISHED = {"results", "cancelled", "deleted", "abandoned", "finished", "final"}


def pick_race_from_calendar(calendar: dict, *, race_no: int | None, track: str | None) -> str | None:
    """Lopp-id från dagskalendern."""
    tracks = [t for t in calendar.get("tracks") or [] if (t.get("sport") or "trot") == "trot"]
    chosen = None
    if track:
        chosen = next((t for t in tracks if track.lower() in str(t.get("name", "")).lower()), None)
    if chosen is None:
        games = calendar.get("games") or {}
        for gtype in MAIN_GAMES:
            for game in games.get(gtype) or []:
                parts = str(game.get("id") or "").split("_")
                if len(parts) >= 3:
                    chosen = next((t for t in tracks if str(t.get("id")) == parts[2]), None)
                    if chosen:
                        break
            if chosen:
                break
    if chosen is None:
        chosen = next((t for t in tracks if (t.get("countryCode") or "").upper() == "SE"), tracks[0] if tracks else None)
    if chosen is None:
        return None
    races = chosen.get("races") or []
    if race_no is not None:
        race = next((r for r in races if int(r.get("number") or 0) == race_no), None)
    else:
        race = next((r for r in races if (r.get("status") or "").lower() not in FINISHED), None)
    return str(race.get("id")) if race else None


def load_race(args) -> dict:
    if args.game_file:
        game = json.loads(Path(args.game_file).read_text(encoding="utf-8"))
        races = game.get("races") or []
        index = (args.race or 1) - 1
        if not (0 <= index < len(races)):
            raise ValueError(f"Filen har {len(races)} lopp, --race {args.race} finns inte.")
        return races[index]
    if args.race_id:
        return get(f"races/{args.race_id}")
    day = args.date or stockholm_today().isoformat()
    calendar = get(f"calendar/day/{day}")
    race_id = pick_race_from_calendar(calendar, race_no=args.race, track=args.track)
    if not race_id:
        raise ValueError(f"Hittade inget passande travlopp {day}.")
    return get(f"races/{race_id}")


def analyze_race(race: dict, *, bets: list[str], budget: float, stake: float | None, evaluation=None) -> dict:
    from mvp_core import load_or_train, score_starters
    import pandas as pd

    race_id = str(race.get("id") or "")
    payload = {"id": race_id, "type": "race", "status": race.get("status"), "races": [dict(race, date=race.get("date") or race_id[:10])]}
    rows = rows_from_game(payload, "race", require_results=False)
    if len(rows) < 2:
        raise ValueError("För få startande hästar i loppet.")
    apply_history(rows, extra_events=history_from_csv(HISTORY_CSV))
    evaluation = evaluation or load_or_train(HISTORY_CSV)
    scored = score_starters(evaluation.fitted, pd.DataFrame(rows))
    runners = sr.runners_from_scored(scored)
    track = race.get("track") or {}
    results = {}
    for bet in bets:
        try:
            results[bet] = sr.race_tips(runners, bet, budget=budget, stake=stake if bet == bets[0] or len(bets) == 1 else None)
        except ValueError as exc:
            results[bet] = {"bet": bet, "error": str(exc)}
    return {
        "race_id": race_id,
        "race_name": race.get("name") or "",
        "race_number": race.get("number") or (int(race_id.split("_")[-1]) if race_id.split("_")[-1].isdigit() else None),
        "track_name": track.get("name") or "",
        "trackcode": track.get("id"),
        "date": str(race.get("date") or race_id[:10]),
        "start_time": race.get("startTime"),
        "distance": race.get("distance"),
        "start_method": race.get("startMethod"),
        "market_source": str(scored["market_source"].iloc[0]),
        "tips": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tips för ett enskilt lopp. Lägger inga spel.")
    parser.add_argument("--bet", default="alla", help="vinnare, plats, tvilling, komb, trio, top7 eller alla.")
    parser.add_argument("--race", type=int, default=None, help="Loppnummer på banan (eller avdelning i --game-file).")
    parser.add_argument("--race-id", default=None, help="ATG:s lopp-id, t.ex. 2026-11-07_9_5.")
    parser.add_argument("--track", default=None, help="Del av banans namn, t.ex. Solvalla.")
    parser.add_argument("--date", default=None, help="Tävlingsdag YYYY-MM-DD (standard idag).")
    parser.add_argument("--game-file", type=Path, default=None, help="Offline: sparad games/{id}-JSON.")
    parser.add_argument("--budget", type=float, default=100.0, help="Budget för Tvilling/Komb/Trio (kr).")
    parser.add_argument("--stake", type=float, default=None, help="Insats per kombination (kr).")
    parser.add_argument("--notify", default="", help="telegram, slack eller båda.")
    args = parser.parse_args(argv)

    if args.bet.strip().lower() in ("alla", "all"):
        bets = list(sr.SINGLE_RACE_TYPES)
    else:
        bets = []
        for part in args.bet.split(","):
            bet = sr.normalize_bet_type(part)
            if bet is None:
                print(f"Okänd spelform '{part}'. Välj {', '.join(sr.SINGLE_RACE_TYPES)} eller alla.", file=sys.stderr)
                return 2
            bets.append(bet)
    if not HISTORY_CSV.exists():
        print(f"Saknar historik: {HISTORY_CSV}", file=sys.stderr)
        return 1
    try:
        race = load_race(args)
        result = analyze_race(race, bets=bets, budget=args.budget, stake=args.stake)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        print(f"ATG svarar inte: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    label = f"{result['track_name']} lopp {result['race_number']} ({result['date']})"
    lines = [DISCLAIMER, "", f"{label}  {result['race_name']}".strip()]
    if result["market_source"] != "odds":
        lines.append("⚠ Vinnarodds saknas. Sannolikheterna bygger mest på grundmodellen.")
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    files = {}
    for bet, tips in result["tips"].items():
        lines.append("")
        if tips.get("error"):
            lines.append(f"{bet.title()}: {tips['error']}")
            continue
        lines.extend(sr.render(tips, ""))
        if bet in ("KOMB", "TRIO", "TVILLING") and result["trackcode"] and result["race_number"]:
            try:
                xml = sr.to_atg_xml(tips, date=result["date"], trackcode=int(result["trackcode"]), raceno=int(result["race_number"]))
                path = LIVE_DIR / atg_export.atg_filename(xml, bet, f"{result['date']}_lopp{result['race_number']}")
                path.write_text(xml, encoding="utf-8")
                files[bet] = str(path)
                lines.append(f"  ATG-fil: {path}")
            except ValueError as exc:
                lines.append(f"  Ingen ATG-fil: {exc}")
    lines += ["", DISCLAIMER]
    text = "\n".join(lines) + "\n"
    safe = result["race_id"].replace("/", "_")
    (LIVE_DIR / f"race_{safe}.txt").write_text(text, encoding="utf-8")
    payload = {**result, "files": files, "generated_at": datetime.now(STOCKHOLM).isoformat(timespec="seconds")}
    body = json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n"
    (LIVE_DIR / f"race_{safe}.json").write_text(body, encoding="utf-8")
    (LIVE_DIR / "race_latest.json").write_text(body, encoding="utf-8")
    print(text, end="")

    channels = {c.strip().lower() for c in args.notify.split(",") if c.strip()}
    if channels:
        short = [label] + [sr.notation(t) for t in result["tips"].values() if not t.get("error")]
        attachment = next((Path(f) for f in files.values()), None)
        for res in notifier.notify("\n".join(short), telegram="telegram" in channels, slack="slack" in channels, attachment=attachment):
            print(f"Notis {res.channel}: {'ok' if res.ok else 'FEL'} – {res.detail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
