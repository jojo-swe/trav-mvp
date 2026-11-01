#!/usr/bin/env python3
"""Hämta nästa V75/V85 och skriv en föreslagen vinnarrad.

Personlig analys — inte finansiell rådgivning. Placera inga spel automatiskt.
ATG förbjuder robotspel (automatiserad kupongoptimering mot andra).

Kör från repots rot:
    python scripts/predict_live.py
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import sys
import urllib.error
from datetime import datetime
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from fetch_atg_sample import (  # noqa: E402
    GAME_TYPES,
    HISTORY_CSV,
    LIVE_DIR,
    LIVE_GAME_TYPES,
    STOCKHOLM,
    apply_history,
    assess_card,
    combo_odds_table,
    discover_vgame,
    fetch_game,
    history_from_csv,
    normalize_game_type,
    rows_from_game,
    save_live_payloads,
    stockholm_today,
)
from mvp_core import run_mvp, score_starters  # noqa: E402
from news_signal import gather_news  # noqa: E402
from decision_layer import RowCandidate, decide, source_text  # noqa: E402

DISCLAIMER = (
    "Personlig analys, inte finansiell rådgivning och inte speltips. "
    "Placera inga spel automatiskt. ATG förbjuder robotspel."
)
# Value-häst tas med i garderingen om den är en annan häst och minst så här
# mycket bättre value än spiken. Jämförelsen är relativ inom avdelningen.
VALUE_EDGE = 1.20


def _num(value, digits: int = 6):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return round(number, digits)


def _fmt(value, spec: str, missing: str = "–") -> str:
    number = _num(value)
    if number is None:
        return missing
    return format(number, spec)


def _horse_bits(row: pd.Series) -> dict:
    return {
        "start_number": int(row["start_number"]),
        "horse_name": row["horse_name"],
        "trainer_name": row.get("trainer_name") or "",
        "model_p": _num(row["model_p"], 4),
        "model_p_raw": _num(row.get("model_p_raw"), 4),
        "model_p_no_odds": _num(row.get("model_p_no_odds"), 4),
        "model_p_no_odds_raw": _num(row.get("model_p_no_odds_raw"), 4),
        "market_p": _num(row["market_p"], 4),
        "value": _num(row["value"], 3),
        "trainer_change": None if pd.isna(row.get("trainer_change")) else int(row["trainer_change"]),
        "distance_form": _num(row.get("distance_form"), 3),
        "prior_starts": None if pd.isna(row.get("prior_starts")) else int(row["prior_starts"]),
        "distance_starts_prior": (
            None
            if pd.isna(row.get("distance_starts_prior"))
            else int(row["distance_starts_prior"])
        ),
        "distance_form_source": row.get("distance_form_source") or "",
    }


def _rank(frame: pd.DataFrame, column: str) -> pd.DataFrame:
    work = frame.copy()
    work["_key"] = pd.to_numeric(work[column], errors="coerce")
    return work.sort_values(
        ["_key", "model_p"], ascending=[False, False], na_position="last"
    ).drop(columns="_key")


def _coupon(picks: list[tuple[int, list[int]]]) -> str:
    """Avdelning och startnummer, t.ex. 1:3-2:4/7-3:1."""
    parts = []
    for leg, numbers in picks:
        horses = "/".join(str(number) for number in numbers)
        parts.append(f"{int(leg)}:{horses}")
    return "-".join(parts)


def _leg_coupon(legs: list[int], numbers: list[int]) -> str:
    return _coupon([(leg, [number]) for leg, number in zip(legs, numbers)])


def _combo_value(joint: float, odds: float | None) -> float | None:
    if odds is None or odds <= 1:
        return None
    return joint * odds


def _apply_combo_values(prepared: list[tuple[int, pd.DataFrame]], combo_odds: dict) -> list[tuple[int, pd.DataFrame]]:
    """DD/LD: value mot kombinationsodds, givet spiken i den andra avdelningen."""
    if len(prepared) != 2 or not combo_odds:
        return prepared
    spik_by_leg = {
        leg: _rank(group, "model_p").iloc[0] for leg, group in prepared
    }
    first, second = (leg for leg, _ in prepared)
    updated = []
    for leg, group in prepared:
        other = second if leg == first else first
        other_spik = spik_by_leg[other]
        values = []
        for _, row in group.iterrows():
            if leg == first:
                pair = (int(row["start_number"]), int(other_spik["start_number"]))
            else:
                pair = (int(other_spik["start_number"]), int(row["start_number"]))
            joint = float(row["model_p"]) * float(other_spik["model_p"])
            values.append(_combo_value(joint, combo_odds.get(pair)))
        group = group.copy()
        group["value"] = values
        updated.append((leg, group))
    return updated


def build_suggestion(scored: pd.DataFrame, combo_odds: dict | None = None) -> dict:
    """Enkelrad, reserver och ett litet favorit+value-system.

    Kuponger skrivs som avdelning:startnummer, till exempel 1:3-2:4/7.
    """
    legs = []
    spik_picks: list[tuple[int, list[int]]] = []
    value_numbers: list[int] = []
    market_numbers: list[int] = []
    no_odds_numbers: list[int] = []
    system_groups: list[list[int]] = []
    leg_ids: list[int] = []

    order = (
        scored[["leg", "race_id"]]
        .drop_duplicates()
        .sort_values("leg")
    )
    prepared = [
        (int(key["leg"]), scored[scored["race_id"] == key["race_id"]].copy())
        for _, key in order.iterrows()
    ]
    prepared = _apply_combo_values(prepared, combo_odds or {})
    for leg, group in prepared:
        by_model = _rank(group, "model_p")
        by_value = _rank(group, "value")
        by_market = _rank(group, "market_p")
        by_no_odds = _rank(group, "model_p_no_odds") if "model_p_no_odds" in group.columns else by_model
        spik = by_model.iloc[0]
        reserves = by_model.iloc[1:3]
        contenders = by_model.head(3)
        value_pick = _rank(contenders, "value").iloc[0]
        market_pick = by_market.iloc[0]
        no_odds_pick = by_no_odds.iloc[0]
        spik_value = _num(spik["value"], 6) or 0.0
        value_value = _num(value_pick["value"], 6)
        gardera = (
            int(value_pick["start_number"]) != int(spik["start_number"])
            and value_value is not None
            and spik_value > 0
            and value_value >= spik_value * VALUE_EDGE
        )
        second = by_model.iloc[1] if len(by_model) > 1 else None
        spik_p = float(spik["model_p"])
        second_p = float(second["model_p"]) if second is not None else 0.0
        bank = second is None or (second_p > 0 and spik_p >= second_p * 1.75) or (
            second_p == 0 and spik_p > 0
        )
        group_numbers = [int(spik["start_number"])]
        if gardera:
            group_numbers.append(int(value_pick["start_number"]))
        leg_ids.append(leg)
        spik_picks.append((leg, [int(spik["start_number"])]))
        value_numbers.append(int(value_pick["start_number"]))
        market_numbers.append(int(market_pick["start_number"]))
        no_odds_numbers.append(int(no_odds_pick["start_number"]))
        system_groups.append(group_numbers)
        head = group.iloc[0]
        legs.append(
            {
                "leg": leg,
                "race_id": head["race_id"],
                "race_name": head.get("race_name") or "",
                "track_name": head.get("track_name") or "",
                "distance": _num(head.get("distance"), 0),
                "start_method": head.get("start_method") or "",
                "field_size": int(head["field_size"]),
                "bank": bool(bank),
                "gardering": gardera,
                "spik": _horse_bits(spik),
                "reserves": [_horse_bits(row) for _, row in reserves.iterrows()],
                "value_pick": _horse_bits(value_pick),
                "market_pick": _horse_bits(market_pick),
                "no_odds_pick": _horse_bits(no_odds_pick),
                "by_model_p": [_horse_bits(row) for _, row in by_model.head(5).iterrows()],
                "by_value": [_horse_bits(row) for _, row in by_value.head(3).iterrows()],
            }
        )

    expanded = list(product(*system_groups))
    combo = None
    if combo_odds and len(leg_ids) == 2:
        spik_a = spik_picks[0][1][0]
        spik_b = spik_picks[1][1][0]
        pair = (spik_a, spik_b)
        odds = combo_odds.get(pair)
        if odds:
            p_a = next(leg["spik"]["model_p"] for leg in legs if leg["leg"] == leg_ids[0])
            p_b = next(leg["spik"]["model_p"] for leg in legs if leg["leg"] == leg_ids[1])
            joint = float(p_a) * float(p_b)
            combo = {
                "pair": list(pair),
                "odds": odds,
                "value": _combo_value(joint, odds),
            }
    differ = [
        leg
        for leg, no_n, mkt_n in zip(leg_ids, no_odds_numbers, market_numbers)
        if no_n != mkt_n
    ]
    return {
        "legs": legs,
        "enkelrad": _coupon(spik_picks),
        "value_rad": _leg_coupon(leg_ids, value_numbers),
        "marknad_rad": _leg_coupon(leg_ids, market_numbers),
        "no_odds_rad": _leg_coupon(leg_ids, no_odds_numbers),
        "no_odds_diff_legs": differ,
        "system_notation": _coupon(
            [(leg, numbers) for leg, numbers in zip(leg_ids, system_groups)]
        ),
        "system_rows": [
            _leg_coupon(leg_ids, list(row)) for row in expanded
        ],
        "n_system_rows": len(expanded),
        "combo": combo,
    }


CALIBRATION_HISTORY = LIVE_DIR.parent / "calibration_history.jsonl"


def track_calibration_history(
    metrics: dict, history_path: Path = CALIBRATION_HISTORY, trailing_n: int = 10
) -> dict:
    """Logga denna körnings tidsplit-holdout-mått och flagga drift mot trenden.

    Det här är prediktion-mot-utfall-återkopplingsloopen i sin enkla form:
    run_mvp()'s tidsplit-holdout ÄR "de senast avslutade loppen modellen inte
    tränats på", så varje körnings log-loss/Brier/ECE mot den holdouten är
    redan en prediktion-vs-utfall-jämförelse. Vi loggar den till en
    append-only jsonl-historik och jämför mot ett rullande snitt av de
    senaste `trailing_n` körningarna. Ingen automatisk omträning/
    hyperparameterjustering triggas av detta — det är en varningssignal för
    en människa (synlig i rapporten), inte ett stängt styrsystem.
    """
    record = {
        "timestamp": datetime.now(STOCKHOLM).isoformat(timespec="seconds"),
        "cut_date": metrics.get("cut_date"),
        "n_total": metrics.get("n_total"),
        "n_train": metrics.get("n_train"),
        "n_test": metrics.get("n_test"),
        "log_loss": metrics.get("log_loss"),
        "brier": metrics.get("brier"),
        "calibrated_log_loss": metrics.get("calibrated_log_loss"),
        "calibrated_brier": metrics.get("calibrated_brier"),
        "calibration_ece": metrics.get("calibration_ece"),
        "roc_auc": metrics.get("roc_auc"),
        "top1_model": metrics.get("top1_model"),
        "top1_market": metrics.get("top1_market"),
    }
    history_path.parent.mkdir(parents=True, exist_ok=True)
    previous = []
    if history_path.exists():
        for line in history_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                previous.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    with history_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    trailing = previous[-trailing_n:]
    if len(trailing) < 5:
        return {
            "status": "otillrackligt_historik",
            "detail": f"{len(trailing)} tidigare körningar loggade (behöver minst 5 för drifttrend).",
            "n_history": len(previous) + 1,
        }
    ll_values = [r["calibrated_log_loss"] for r in trailing if r.get("calibrated_log_loss") is not None]
    brier_values = [r["calibrated_brier"] for r in trailing if r.get("calibrated_brier") is not None]
    avg_ll = sum(ll_values) / len(ll_values) if ll_values else None
    avg_brier = sum(brier_values) / len(brier_values) if brier_values else None
    cur_ll = record["calibrated_log_loss"]
    cur_brier = record["calibrated_brier"]
    worse_ll = cur_ll is not None and avg_ll and cur_ll > avg_ll * 1.15
    worse_brier = cur_brier is not None and avg_brier and cur_brier > avg_brier * 1.15
    status = "DRIFT" if (worse_ll or worse_brier) else "stabil"
    detail = (
        f"Kalibrerad log-loss {cur_ll:.4f} (snitt senaste {len(trailing)}: {avg_ll:.4f}), "
        f"Brier {cur_brier:.4f} (snitt: {avg_brier:.4f})."
    )
    if status == "DRIFT":
        detail += " >=15% sämre än det rullande snittet — värt att se över features/half-life/data."
    return {"status": status, "detail": detail, "n_history": len(previous) + 1}


def apply_news_adjustments(scored: pd.DataFrame, adjustments: dict[str, float]) -> pd.DataFrame:
    """Vikta om model_p med nyhetsjusteringar innan rankning/system.

    Multiplicerar matchande hästars model_p med sin justeringsfaktor, sedan
    renormaliserar inom avdelningen så att totalsumman per avdelning är
    oförändrad (vi vill omfördela sannolikhet mellan hästar, inte låtsas
    att modellen blivit mer eller mindre säker totalt sett). value räknas
    om efter justeringen.
    """
    if not adjustments:
        return scored
    out = scored.copy()
    factor = out["horse_name"].map(adjustments).fillna(1.0)
    pre = out["model_p"].astype(float)
    adjusted = pre * factor
    sum_pre = pre.groupby(out["race_id"]).transform("sum")
    sum_adj = adjusted.groupby(out["race_id"]).transform("sum")
    scale = (sum_pre / sum_adj.replace(0, np.nan)).fillna(1.0)
    out["model_p"] = adjusted * scale
    market = pd.to_numeric(out["market_p"], errors="coerce")
    out["value"] = out["model_p"] / market
    return out


def rank_candidate_rows(scored: pd.DataFrame, max_rows: int = 50, per_leg: int = 4) -> dict:
    """Full ranked lista över kandidatrader, bäst till sämst — inte bara en kollapsad rad.

    Tar de `per_leg` högst rankade (på model_p) hästarna per avdelning och
    rankar ALLA kombinationer av dem bäst-till-sämst på produkten av
    model_p över avdelningarna (via summa av log-sannolikheter, vilket ger
    samma ordning utan att behöva räkna ut varje produkt separat).

    Att räkna ut *varenda* kombination av samtliga startande (utan att
    begränsa per avdelning) är kombinatoriskt omöjligt för ett V85 — redan
    11*12*11*15*12*12*... blir fort hundratals miljoner rader. Vi begränsar
    därför till de `per_leg` mest sannolika per avdelning (konfigurerbart)
    och rankar den fulla korsprodukten av DEM, bäst till sämst, med en
    heap-baserad k-bästa-sökning (samma princip som "k smallest sums från
    N sorterade listor") så att vi slipper bygga hela korsprodukten i
    minnet när den är stor.
    """
    order = scored[["leg", "race_id"]].drop_duplicates().sort_values("leg")
    leg_candidates: list[list[tuple[int, float, str]]] = []
    leg_ids: list[int] = []
    for _, key in order.iterrows():
        leg_ids.append(int(key["leg"]))
        group = scored[scored["race_id"] == key["race_id"]].copy()
        ranked_group = _rank(group, "model_p").head(max(per_leg, 1))
        cands = [
            (int(row["start_number"]), float(row["model_p"]), str(row["horse_name"]))
            for _, row in ranked_group.iterrows()
        ]
        leg_candidates.append(cands)

    n_legs = len(leg_candidates)
    total_space = 1
    for cands in leg_candidates:
        total_space *= max(len(cands), 1)

    if n_legs == 0 or any(not cands for cands in leg_candidates):
        return {
            "rows": [],
            "candidates_per_leg": per_leg,
            "total_candidate_space": 0,
            "n_rows_returned": 0,
        }

    logs = [[math.log(max(p, 1e-9)) for _, p, _ in cands] for cands in leg_candidates]
    start = tuple([0] * n_legs)
    visited = {start}
    heap: list[tuple[float, tuple[int, ...]]] = [
        (-sum(logs[i][0] for i in range(n_legs)), start)
    ]
    want = min(max_rows, total_space)
    results = []
    while heap and len(results) < want:
        neg_score, idxs = heapq.heappop(heap)
        score = -neg_score
        numbers = [leg_candidates[i][idxs[i]][0] for i in range(n_legs)]
        names = [leg_candidates[i][idxs[i]][2] for i in range(n_legs)]
        results.append(
            {
                "numbers": numbers,
                "coupon": _leg_coupon(leg_ids, numbers),
                "horse_names": names,
                "combined_probability": math.exp(score),
                "log_score": score,
            }
        )
        for leg in range(n_legs):
            if idxs[leg] + 1 < len(leg_candidates[leg]):
                nxt = list(idxs)
                nxt[leg] += 1
                nxt_t = tuple(nxt)
                if nxt_t not in visited:
                    visited.add(nxt_t)
                    s = sum(logs[i][nxt_t[i]] for i in range(n_legs))
                    heapq.heappush(heap, (-s, nxt_t))
    for rank, row in enumerate(results, start=1):
        row["rank"] = rank
    return {
        "rows": results,
        "candidates_per_leg": per_leg,
        "total_candidate_space": total_space,
        "n_rows_returned": len(results),
    }


def render_report(
    *,
    hit_date: str,
    game_type: str,
    game_id: str,
    status: str,
    start_time: str | None,
    track: str,
    metrics: dict,
    n_full: int,
    n_hist_horses: int,
    n_distance_form: int,
    n_starters: int,
    suggestion: dict,
    ranked: dict,
    news,
    decision,
    drift: dict,
    paths: dict[str, Path],
) -> str:
    lines = [
        DISCLAIMER,
        "",
    ]
    if getattr(news, "failed", False) and getattr(news, "warning", ""):
        lines.append(news.warning)
        lines.append("")
    lines += [
        f"Spel: {game_type}  {game_id}",
        f"Dag: {hit_date}   Status: {status or '–'}   Bana: {track or '–'}",
        f"Start: {start_time or '–'}   Avdelningar: {len(suggestion['legs'])}",
        (
            f"Modell: HistGradientBoosting tränad på {n_full} starter före "
            f"{metrics.get('cut_date')} ({HISTORY_CSV.name}). "
            "Samma modell kalibreras på holdouten och scorar live. "
            "Varianten utan aktuella odds utelämnar market_implied_prob, "
            "market_share_pool och market_share_missing."
        ),
        (
            f"Tidsplit-test (före {metrics.get('cut_date')} / från {metrics.get('cut_date')}): "
            f"log-loss {_fmt(metrics.get('log_loss'), '.4f')}, "
            f"Brier {_fmt(metrics.get('brier'), '.4f')}, "
            f"AUC {_fmt(metrics.get('roc_auc'), '.4f')}, "
            f"top-1 modell {metrics.get('top1_model_count')}/{metrics.get('n_races')} "
            f"= {_fmt(metrics.get('top1_model'), '.1%')}, "
            f"marknadsfavorit {metrics.get('top1_market_count')}/{metrics.get('n_races')} "
            f"= {_fmt(metrics.get('top1_market'), '.1%')}."
        ),
        (
            f"Historik mot live-startlistan: {n_hist_horses}/{n_starters} "
            f"({(n_hist_horses / n_starters) if n_starters else 0:.1%}) har minst en tidigare start. "
            f"Distansform från tidigare starter i samma klass: {n_distance_form}/{n_starters} "
            f"({(n_distance_form / n_starters) if n_starters else 0:.1%}). "
            "Saknas tidigare start blir tränarbyte=0. Saknas samma distansklass används rekordet i klassen."
        ),
        "marknad = normaliserad 1/vinnarodds (historiskt stängningsodds, live är aktuellt odds). value = model_p / marknad.",
        "Personlig analys. Inga kuponger skickas och inga spel läggs.",
        "",
        "════════════════════════════════════════",
        "ENKEL VINNARRAD  (högst model_p per avdelning)",
        "════════════════════════════════════════",
        suggestion["enkelrad"],
        "",
        "UTAN AKTUELLA ODDS  (bredvid marknadsfavoriten)",
        f"Utan odds:  {suggestion['no_odds_rad']}",
        f"Marknad:    {suggestion['marknad_rad']}",
        (
            "Skiljer sig i avdelning: "
            + (", ".join(str(leg) for leg in suggestion["no_odds_diff_legs"]) or "ingen")
        ),
    ]
    if suggestion.get("combo"):
        combo = suggestion["combo"]
        lines.append(
            f"Kombinationsodds för enkelraden: {combo['odds']:.2f}  "
            f"value={_fmt(combo['value'], '.2f')}  "
            "(model_p avd1 × model_p avd2 × odds)."
        )
    lines.append("")
    for leg in suggestion["legs"]:
        spik = leg["spik"]
        role = "spik" if leg["bank"] else "öppen"
        lines.append(
            f"Avd {leg['leg']}  #{spik['start_number']} {spik['horse_name']}  "
            f"model_p={spik['model_p']:.3f}  rå={_fmt(spik.get('model_p_raw'), '.3f')}  "
            f"marknad={_fmt(spik['market_p'], '.3f')}  "
            f"value={_fmt(spik['value'], '.2f')}  "
            f"tränarbyte={spik['trainer_change']}  "
            f"distansform={_fmt(spik['distance_form'], '.3f')}  "
            f"tidigare={spik.get('prior_starts')}  "
            f"distansstarter={spik.get('distance_starts_prior')}  ({role})"
        )

    lines += [
        "",
        "════════════════════════════════════════",
        "PER AVDELNING",
        "════════════════════════════════════════",
    ]
    for leg in suggestion["legs"]:
        distance = leg["distance"]
        distance_s = str(int(distance)) if distance is not None else "–"
        lines.append(
            f"Avd {leg['leg']}  {leg['track_name']}  {distance_s} m  "
            f"{leg['start_method']}  {leg['field_size']} startande"
        )
        if leg["race_name"]:
            lines.append(f"  {leg['race_name']}")
        no_odds = leg.get("no_odds_pick") or {}
        market = leg.get("market_pick") or {}
        lines.append(
            f"  Utan odds: #{no_odds.get('start_number')} {no_odds.get('horse_name')}  "
            f"model_p={_fmt(no_odds.get('model_p_no_odds'), '.3f')}  "
            f"rå={_fmt(no_odds.get('model_p_no_odds_raw'), '.3f')}"
        )
        lines.append(
            f"  Marknad:   #{market.get('start_number')} {market.get('horse_name')}  "
            f"marknad={_fmt(market.get('market_p'), '.3f')}"
        )
        lines.append("  Rankad på model_p (kalibrerad; rå visas också)")
        for rank, horse in enumerate(leg["by_model_p"], start=1):
            lines.append(_line_from_bits(rank, horse))
        lines.append("  Rankad på value")
        for rank, horse in enumerate(leg["by_value"], start=1):
            lines.append(_line_from_bits(rank, horse))
        reserves = leg["reserves"]
        if reserves:
            names = ", ".join(
                f"#{horse['start_number']} {horse['horse_name']}" for horse in reserves
            )
            lines.append(f"  Reserv: {names}")
        lines.append("")

    lines += [
        "════════════════════════════════════════",
        "RANKADE RADER  (bäst till sämst, inte bara en kollapsad rad)",
        "════════════════════════════════════════",
        (
            f"Topp {ranked['candidates_per_leg']} hästar (på model_p) per avdelning, "
            f"alla kombinationer av dem rankade på kombinerad sannolikhet. "
            f"Fullt korsutrymme med den begränsningen: {ranked['total_candidate_space']:,} rader. "
            f"Visar {ranked['n_rows_returned']} högst rankade."
        ),
    ]
    for row in ranked["rows"][:30]:
        lines.append(
            f"  {row['rank']:>3}. {row['coupon']:<24} "
            f"P(hela raden)~={row['combined_probability']:.6f}"
        )
    if ranked["n_rows_returned"] > 30:
        lines.append(f"  … {ranked['n_rows_returned'] - 30} fler rader i suggested_rows.json (ranked_rows).")

    lines += [
        "",
        "════════════════════════════════════════",
        "NYHETER  (sökning innan scoring)",
        "════════════════════════════════════════",
        news.note or "(ingen notering)",
    ]
    if news.flags:
        lines.append("Flaggor (kontrollera ATG:s startlista innan ev. spel):")
        lines.extend(f"  - {flag}" for flag in news.flags)
    else:
        lines.append("Inga skade-/strykningsflaggor hittade i sökningen.")

    lines += [
        "",
        "════════════════════════════════════════",
        "BESLUT  (typad sammanfattning av topp-raden)",
        "════════════════════════════════════════",
        f"Säkerhet: {decision.confidence}",
        source_text(decision.source),
        decision.headline,
        decision.rationale,
    ]

    lines += [
        "",
        "════════════════════════════════════════",
        "KALIBRERING / DRIFT  (prediktion vs. utfall över tid)",
        "════════════════════════════════════════",
        (
            f"Tidsplit-holdout (de senast avslutade loppen modellen inte tränats på): "
            f"ECE={_fmt(metrics.get('calibration_ece'), '.4f')}  "
            f"kalibrerad log-loss={_fmt(metrics.get('calibrated_log_loss'), '.4f')} "
            f"(rå={_fmt(metrics.get('log_loss'), '.4f')})  "
            f"kalibrerad Brier={_fmt(metrics.get('calibrated_brier'), '.4f')} "
            f"(rå={_fmt(metrics.get('brier'), '.4f')})."
        ),
        f"Status: {drift['status']}   ({drift['n_history']} körningar loggade totalt)",
        drift["detail"],
        "Logg: data/calibration_history.jsonl (en rad per körning, används för drifttrenden ovan).",
    ]

    lines += [
        "",
        "════════════════════════════════════════",
        "SYSTEM  (favoriter + value, legacy — se RANKADE RADER ovan för huvudresultatet)",
        "════════════════════════════════════════",
        f"Rad A  modellfavorit:  {suggestion['enkelrad']}",
        (
            f"Rad B  value (bästa value bland topp-3 model_p):  "
            f"{suggestion['value_rad']}"
        ),
        f"Rad C  spelfavorit (marknad):  {suggestion['marknad_rad']}",
        (
            f"Gardering: value-hästen läggs till där den skiljer sig och value är "
            f">= {VALUE_EDGE:.2f} × spikens value."
        ),
        f"System: {suggestion['system_notation']}   ({suggestion['n_system_rows']} rader)",
    ]
    rows = suggestion["system_rows"]
    if suggestion["n_system_rows"] <= 16:
        for index, row in enumerate(rows, start=1):
            lines.append(f"  {index:>2}. {row}")
    else:
        lines.append("  För många rader att lista var för sig — använd notationen ovan.")
    lines += [
        "",
        "Filer:",
        f"  {paths['starters']}",
        f"  {paths['game']}",
        f"  {paths['calendar']}",
        f"  {paths['text']}",
        f"  {paths['json']}",
        "",
        DISCLAIMER,
    ]
    return "\n".join(lines) + "\n"


def _line_from_bits(rank: int, horse: dict) -> str:
    change = horse["trainer_change"]
    change_s = "–" if change is None else str(change)
    return (
        f"  {rank:>2}. #{horse['start_number']:<2} {str(horse['horse_name']):<22} "
        f"model_p={_fmt(horse['model_p'], '.3f')}  "
        f"rå={_fmt(horse.get('model_p_raw'), '.3f')}  "
        f"marknad={_fmt(horse['market_p'], '.3f')}  "
        f"value={_fmt(horse['value'], '.2f')}  "
        f"tränarbyte={change_s}  "
        f"distansform={_fmt(horse['distance_form'], '.3f')}  "
        f"tidigare={horse.get('prior_starts')}  "
        f"distansstarter={horse.get('distance_starts_prior')}"
    )


def write_refusal(text_path: Path, json_path: Path, message: str, code: int, **extra) -> None:
    """Skriv ett avslag utan kupong, så en gammal rad inte ligger kvar."""
    body = "\n".join(
        [DISCLAIMER, "", message, "", "Ingen rad skrivs.", "", DISCLAIMER]
    ) + "\n"
    text_path.parent.mkdir(parents=True, exist_ok=True)
    text_path.write_text(body, encoding="utf-8")
    payload = {
        "disclaimer": DISCLAIMER,
        "found": False,
        "refused": True,
        "error_code": code,
        "message": message,
        "enkelrad": None,
        "value_rad": None,
        "system_notation": None,
    }
    payload.update(extra)
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def render_no_game(start: str, days: int, discovered) -> str:
    lines = [
        DISCLAIMER,
        "",
        f"Ingen spelbar V75/V85 med publicerad startlista mellan {start} och {days - 1} dagar framåt.",
    ]
    if discovered.placeholders:
        first = discovered.placeholders[0]
        lines.append(
            f"Närmaste platshållare: {first['game_type']} {first['date']} "
            f"(status {first['status']}, inget spel-id ännu)."
        )
    if discovered.errors:
        lines.append("Kalenderfel:")
        lines.extend(f"  {err}" for err in discovered.errors)
    lines += ["", DISCLAIMER]
    return "\n".join(lines) + "\n"


def _parse_date(text: str):
    return datetime.strptime(text, "%Y-%m-%d").date()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Hämta nästa V75/V85 och skriv en föreslagen vinnarrad. Lägger inga spel."
    )
    parser.add_argument(
        "--days",
        type=int,
        default=14,
        help="Antal dagar framåt från startdatum, inklusive idag (standard 14).",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Startdatum YYYY-MM-DD. Standard är idag i Europe/Stockholm.",
    )
    parser.add_argument(
        "--game-type",
        default=None,
        help=(
            "Speltyp: V75, V85, V86, V64, V65, V5, V4, V3, GS75, DD eller LD. "
            "Utan argument söks V75 och därefter V85."
        ),
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=50,
        help="Max antal rankade rader att beräkna/visa (standard 50).",
    )
    parser.add_argument(
        "--candidates-per-leg",
        type=int,
        default=4,
        help="Hur många topphästar (på model_p) per avdelning som ingår i rankningen (standard 4).",
    )
    parser.add_argument(
        "--no-news",
        action="store_true",
        help="Hoppa över nyhetsinhämtningen (ingen nätsökning efter skador/strykningar).",
    )
    parser.add_argument(
        "--max-news-queries",
        type=int,
        default=12,
        help="Max antal nyhetssökningar per körning (standard 12).",
    )
    args = parser.parse_args(argv)
    if args.days < 1:
        print("days måste vara minst 1", file=sys.stderr)
        return 2
    if args.game_type:
        game_types = (normalize_game_type(args.game_type),)
        if game_types[0] is None:
            known = ", ".join(GAME_TYPES)
            print(f"Okänd speltyp {args.game_type}. Välj en av: {known}", file=sys.stderr)
            return 2
    else:
        game_types = LIVE_GAME_TYPES

    start = _parse_date(args.date) if args.date else stockholm_today()
    print(
        f"Söker {'/'.join(game_types)} från {start.isoformat()} och {args.days - 1} dagar framåt "
        "(Europe/Stockholm). Hämtar kalender med paus mellan anrop…"
    )
    discovered = discover_vgame(start, days=args.days, game_types=game_types)
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    text_path = LIVE_DIR / "suggested_rows.txt"
    json_path = LIVE_DIR / "suggested_rows.json"

    if discovered.hit is None:
        report = render_no_game(start.isoformat(), args.days, discovered)
        text_path.write_text(report, encoding="utf-8")
        json_path.write_text(
            json.dumps(
                {
                    "disclaimer": DISCLAIMER,
                    "found": False,
                    "start": start.isoformat(),
                    "days": args.days,
                    "placeholders": discovered.placeholders,
                    "errors": discovered.errors,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(report, end="")
        return 0

    hit = discovered.hit
    print(f"Hittade {hit.game_type} {hit.game_id} ({hit.status}). Hämtar spelomgång…")
    try:
        game = fetch_game(hit.game_id)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        print(f"Kunde inte hämta {hit.game_id}: {exc}", file=sys.stderr)
        return 1

    rows = rows_from_game(game, hit.game_type, require_results=False)
    problem = assess_card(game, rows, hit.game_type)
    if not problem["ok"]:
        write_refusal(
            text_path,
            json_path,
            problem["message"],
            problem["code"],
            game_type=hit.game_type,
            game_id=hit.game_id,
            date=hit.date,
        )
        print(problem["message"], file=sys.stderr)
        return int(problem["code"])
    if not HISTORY_CSV.exists():
        print(
            f"Saknar historik: {HISTORY_CSV}. Kör först "
            "python scripts/fetch_atg_sample.py --expand --from-date 2025-10-10 "
            "--to-date 2026-10-09 --game-id V85_2026-10-10_5_6",
            file=sys.stderr,
        )
        return 1

    history = history_from_csv(HISTORY_CSV)
    apply_history(rows, extra_events=history)
    paths = save_live_payloads(hit, game, rows)
    paths["text"] = text_path
    paths["json"] = json_path
    track = next((row.get("track_name") for row in rows if row.get("track_name")), "")

    print("Söker trav-nyheter (skador/strykningar/form)…")
    news = gather_news(
        track_name=track,
        horse_names=sorted({r.get("horse_name") for r in rows if r.get("horse_name")}),
        driver_names=sorted({r.get("driver_name") for r in rows if r.get("driver_name")}),
        trainer_names=sorted({r.get("trainer_name") for r in rows if r.get("trainer_name")}),
        max_entity_queries=args.max_news_queries,
        enabled=not args.no_news,
    )
    print(f"  {news.note or ('nyhetssteg avstängt' if not news.queried else 'klart')}")

    print("Tränar modell på historiska starter…")
    evaluation = run_mvp(HISTORY_CSV)
    if evaluation.fitted is None or evaluation.fitted_no_odds is None:
        print("Modellen kunde inte tränas.", file=sys.stderr)
        return 1
    fitted = evaluation.fitted
    drift = track_calibration_history(evaluation.metrics)
    frame = pd.DataFrame(rows)
    scored = score_starters(fitted, frame)
    scored_no_odds = score_starters(evaluation.fitted_no_odds, frame)
    scored["model_p_no_odds"] = scored_no_odds["model_p"].to_numpy()
    scored["model_p_no_odds_raw"] = scored_no_odds["model_p_raw"].to_numpy()
    scored = apply_news_adjustments(scored, news.adjustments)
    spec = GAME_TYPES[normalize_game_type(hit.game_type)]
    combo_odds = combo_odds_table(game, spec["pool_key"]) if spec["combo"] else None
    suggestion = build_suggestion(scored, combo_odds=combo_odds)
    ranked = rank_candidate_rows(scored, max_rows=args.max_rows, per_leg=args.candidates_per_leg)
    legs_open = sum(1 for leg in suggestion["legs"] if not leg["bank"])
    decision = decide(
        [
            RowCandidate(rank=r["rank"], coupon=r["coupon"], combined_probability=r["combined_probability"])
            for r in ranked["rows"]
        ],
        legs_open=legs_open,
        news_flags=tuple(
            ([news.warning] if news.failed and news.warning else []) + list(news.flags)
        ),
    )
    n_hist = sum(1 for row in rows if (row.get("prior_starts") or 0) > 0)
    n_dist = sum(1 for row in rows if (row.get("distance_starts_prior") or 0) > 0)
    report = render_report(
        hit_date=hit.date,
        game_type=hit.game_type,
        game_id=hit.game_id,
        status=game.get("status") or hit.status,
        start_time=hit.start_time,
        track=track,
        metrics=evaluation.metrics,
        n_full=fitted.n_rows,
        n_hist_horses=n_hist,
        n_distance_form=n_dist,
        n_starters=len(rows),
        suggestion=suggestion,
        ranked=ranked,
        news=news,
        decision=decision,
        drift=drift,
        paths=paths,
    )
    text_path.write_text(report, encoding="utf-8")
    payload = {
        "disclaimer": DISCLAIMER,
        "found": True,
        "generated_at": datetime.now(STOCKHOLM).isoformat(timespec="seconds"),
        "game_type": hit.game_type,
        "game_id": hit.game_id,
        "date": hit.date,
        "status": game.get("status") or hit.status,
        "start_time": hit.start_time,
        "track_name": track,
        "trained_on_rows": fitted.n_rows,
        "evaluation": evaluation.metrics,
        "starters_with_history": n_hist,
        "starters_with_distance_form": n_dist,
        "starters": len(rows),
        "history_coverage": (n_hist / len(rows)) if rows else None,
        "distance_form_coverage": (n_dist / len(rows)) if rows else None,
        "history_csv": str(HISTORY_CSV),
        "enkelrad": suggestion["enkelrad"],
        "value_rad": suggestion["value_rad"],
        "marknad_rad": suggestion["marknad_rad"],
        "no_odds_rad": suggestion["no_odds_rad"],
        "no_odds_diff_legs": suggestion["no_odds_diff_legs"],
        "combo": suggestion.get("combo"),
        "system_notation": suggestion["system_notation"],
        "n_system_rows": suggestion["n_system_rows"],
        "system_rows": suggestion["system_rows"],
        "ranked_rows": ranked["rows"],
        "ranked_rows_meta": {
            "candidates_per_leg": ranked["candidates_per_leg"],
            "total_candidate_space": ranked["total_candidate_space"],
            "n_rows_returned": ranked["n_rows_returned"],
        },
        "news": {
            "queried": news.queried,
            "note": news.note,
            "flags": list(news.flags),
            "adjustments": news.adjustments,
            "n_items_found": len(news.items),
        },
        "decision": {
            "confidence": decision.confidence,
            "headline": decision.headline,
            "rationale": decision.rationale,
            "risk_flags": list(decision.risk_flags),
            "source": decision.source,
        },
        "calibration": {
            "ece": evaluation.metrics.get("calibration_ece"),
            "log_loss_raw": evaluation.metrics.get("log_loss"),
            "log_loss_calibrated": evaluation.metrics.get("calibrated_log_loss"),
            "brier_raw": evaluation.metrics.get("brier"),
            "brier_calibrated": evaluation.metrics.get("calibrated_brier"),
            "reliability_curve": evaluation.calibration_curve,
        },
        "drift": drift,
        "legs": suggestion["legs"],
        "files": {name: str(path) for name, path in paths.items()},
    }
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(report, end="")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
