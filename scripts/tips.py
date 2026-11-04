#!/usr/bin/env python3
"""Spikar, value-hästar och system inom budget.

Indata är en scorad startlista från mvp_core.score_starters, med model_p
(summerar till 1 per lopp), market_p och pool_share (V-spelets streck).

Spik: en häst vars vinstchans är hög och klart högre än tvåans.
På osedda lopp (aug-okt 2026) vann modellens favorit med p 0,6-1,0 i
68 % av loppen när modellen sa 68 % och marknaden 61 %. Starka favoriter
är alltså ofta underspelade, och det är dem spikreglerna letar efter.

Systemet väljer hästar girigt: varje steg lägger till den häst som höjer
chansen för alla rätt mest per krona, tills budgeten är slut.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# Radpris i kronor. Källa: ATG kundservice (nov 2026) och omatg.se för V75.
ROW_PRICE: dict[str, float] = {
    "V75": 0.60,
    "V85": 0.50,
    "V86": 0.25,
    "GS75": 1.0,
    "V65": 1.0,
    "V64": 1.0,
    "V5": 1.0,
    "V4": 2.0,
    "V3": 10.0,
    "DD": 5.0,
    "LD": 5.0,
}
MIN_STAKE = 5.0

STRONG_SPIKE_P = 0.50
STRONG_SPIKE_RATIO = 1.8
SPIKE_P = 0.40
SPIKE_RATIO = 1.5
UNDERPLAYED = 1.10   # model_p / pool_share
OVERPLAYED = 0.80
VALUE_POOL = 1.30
VALUE_ODDS = 1.15
VALUE_MIN_P = 0.08


def _f(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


@dataclass
class LegTip:
    leg: int
    race_id: str
    ranked: list[dict]
    spike_level: str  # "stark", "spik" eller ""
    spike_note: str
    chosen: list[int] = field(default_factory=list)
    reserves: list[int] = field(default_factory=list)

    @property
    def top(self) -> dict:
        return self.ranked[0]


def _horse(row: pd.Series) -> dict:
    return {
        "start_number": int(row["start_number"]),
        "horse_name": str(row.get("horse_name") or ""),
        "driver_name": str(row.get("driver_name") or ""),
        "p": _f(row.get("model_p")) or 0.0,
        "p_no_odds": _f(row.get("model_p_no_odds")),
        "market_p": _f(row.get("market_p")),
        "pool_share": _f(row.get("pool_share")),
        "pool_value": _f(row.get("pool_value")),
        "value": _f(row.get("value")),
        "odds": (1.0 / _f(row.get("market_p"))) if _f(row.get("market_p")) else None,
        "market_source": str(row.get("market_source") or "none"),
        # ATG:s karriärstatistik (före loppet) räknas också, så en rutinerad
        # häst inte ser ny ut bara för att vår historik är kort.
        "prior_starts": int(max(_f(row.get("prior_starts")) or 0, _f(row.get("life_starts")) or 0)),
        "recent_unplaced_rate": _f(row.get("recent_unplaced_rate")),
    }


def leg_tips(scored: pd.DataFrame) -> list[LegTip]:
    order = scored[["leg", "race_id"]].drop_duplicates().sort_values("leg")
    tips: list[LegTip] = []
    for _, key in order.iterrows():
        group = scored[scored["race_id"] == key["race_id"]]
        ranked = [_horse(row) for _, row in group.sort_values("model_p", ascending=False).iterrows()]
        top = ranked[0]
        second_p = ranked[1]["p"] if len(ranked) > 1 else 0.0
        ratio = top["p"] / second_p if second_p > 0 else float("inf")
        level = ""
        if top["p"] >= STRONG_SPIKE_P and ratio >= STRONG_SPIKE_RATIO:
            level = "stark"
        elif top["p"] >= SPIKE_P and ratio >= SPIKE_RATIO:
            level = "spik"
        notes = [f"{top['p']:.0%} vinstchans, {ratio:.1f}× tvåan" if second_p else f"{top['p']:.0%}"]
        # Ingen spik utan marknad, med för lite historik eller med många
        # galopper/oplaceringar i rad (galopp är vanligaste sättet en
        # favorit förlorar).
        blockers = []
        if top["market_source"] == "none":
            blockers.append("ingen marknad")
        if top["prior_starts"] < 3:
            blockers.append(f"bara {top['prior_starts']} tidigare starter")
        unplaced = top["recent_unplaced_rate"]
        if unplaced is not None and unplaced > 0.4:
            blockers.append(f"{unplaced:.0%} oplacerad/galopp senaste starterna")
        if level and blockers:
            notes.append("ingen spik: " + ", ".join(blockers))
            level = ""
        pv = top["pool_value"]
        if pv is not None:
            if pv >= UNDERPLAYED:
                notes.append(f"underspelad: {top['pool_share']:.0%} streck")
            elif pv < OVERPLAYED:
                notes.append(f"överspelad: {top['pool_share']:.0%} streck")
            else:
                notes.append(f"{top['pool_share']:.0%} streck")
        tips.append(
            LegTip(
                leg=int(key["leg"]),
                race_id=str(key["race_id"]),
                ranked=ranked,
                spike_level=level,
                spike_note=", ".join(notes),
            )
        )
    return tips


def _order_key(horse: dict, mode: str) -> float:
    if mode == "value" and horse["pool_value"] is not None:
        # Skev mot hästar som är mindre spelade än chansen: bättre utdelning.
        return horse["p"] * min(max(horse["pool_value"], 0.25), 3.0) ** 0.5
    return horse["p"]


def build_system(
    tips: list[LegTip],
    *,
    game_type: str,
    budget: float,
    mode: str = "prob",
    max_per_leg: int = 8,
) -> dict:
    """Välj hästar per avdelning inom budget.

    mode="prob": maximera chansen för alla rätt.
    mode="value": som prob men föredrar hästar med lågt streck i förhållande
    till chansen, för högre förväntad utdelning.
    Starka spikar hålls ensamma.
    """
    price = ROW_PRICE.get(game_type.upper(), 1.0)
    candidates = [sorted(t.ranked, key=lambda h: _order_key(h, mode), reverse=True) for t in tips]
    locked = [t.spike_level == "stark" for t in tips]
    # En stark spik är alltid avdelningens högsta chans, även i value-läget.
    for i, tip in enumerate(tips):
        if locked[i]:
            candidates[i] = [tip.top] + [h for h in candidates[i] if h is not tip.top]
    chosen = [[c[0]] for c in candidates]

    def rows() -> int:
        return int(np.prod([len(c) for c in chosen])) if chosen else 0

    while True:
        best = None
        current_rows = rows()
        for i, cands in enumerate(candidates):
            if locked[i] or len(chosen[i]) >= min(max_per_leg, len(cands)):
                continue
            new_rows = current_rows // len(chosen[i]) * (len(chosen[i]) + 1)
            if new_rows * price > budget + 1e-9:
                continue
            nxt = cands[len(chosen[i])]
            covered = sum(h["p"] for h in chosen[i])
            gain = math.log((covered + nxt["p"]) / covered) if covered > 0 else float("inf")
            cost = math.log((len(chosen[i]) + 1) / len(chosen[i]))
            score = gain / cost
            if best is None or score > best[0]:
                best = (score, i, nxt)
        if best is None or best[0] < 0.05:
            break
        chosen[best[1]].append(best[2])

    legs_out = []
    hit_probs = []
    for tip, picks, cands in zip(tips, chosen, candidates):
        numbers = sorted(h["start_number"] for h in picks)
        tip.chosen = numbers
        tip.reserves = [h["start_number"] for h in tip.ranked if h["start_number"] not in numbers][:2]
        covered = sum(h["p"] for h in picks)
        hit_probs.append(covered)
        legs_out.append(
            {
                "leg": tip.leg,
                "numbers": numbers,
                "reserves": tip.reserves,
                "covered_p": covered,
                "spike_level": tip.spike_level,
            }
        )
    n_rows = rows()
    cost = n_rows * price
    distribution = correct_distribution(hit_probs)
    n_legs = len(tips)
    return {
        "mode": mode,
        "game_type": game_type.upper(),
        "row_price": price,
        "budget": budget,
        "n_rows": n_rows,
        "cost_sek": round(max(cost, MIN_STAKE if n_rows else 0.0), 2),
        "legs": legs_out,
        "notation": "-".join(f"{l['leg']}:{'/'.join(str(n) for n in l['numbers'])}" for l in legs_out),
        "p_all_correct": float(np.prod(hit_probs)) if hit_probs else 0.0,
        "p_correct": {
            f"{k} rätt": float(distribution[k]) for k in range(n_legs, max(n_legs - 3, -1), -1)
        },
    }


def correct_distribution(hit_probs: list[float]) -> list[float]:
    """Sannolikhet för exakt k rätt (oberoende avdelningar)."""
    dist = [1.0]
    for p in hit_probs:
        p = min(max(p, 0.0), 1.0)
        nxt = [0.0] * (len(dist) + 1)
        for k, value in enumerate(dist):
            nxt[k] += value * (1 - p)
            nxt[k + 1] += value * p
        dist = nxt
    return dist


def spikes(tips: list[LegTip]) -> list[dict]:
    out = []
    for tip in tips:
        if not tip.spike_level:
            continue
        top = tip.top
        out.append(
            {
                "leg": tip.leg,
                "level": tip.spike_level,
                "start_number": top["start_number"],
                "horse_name": top["horse_name"],
                "p": top["p"],
                "market_p": top["market_p"],
                "pool_share": top["pool_share"],
                "pool_value": top["pool_value"],
                "odds": top["odds"],
                "note": tip.spike_note,
            }
        )
    out.sort(key=lambda s: s["p"], reverse=True)
    return out


def value_horses(tips: list[LegTip], limit: int = 8) -> list[dict]:
    """Hästar med tydligt högre chans än streck eller odds säger."""
    out = []
    for tip in tips:
        for horse in tip.ranked:
            if horse["p"] < VALUE_MIN_P:
                continue
            reasons = []
            if horse["pool_value"] is not None and horse["pool_value"] >= VALUE_POOL:
                reasons.append(f"chans {horse['p']:.0%} mot streck {horse['pool_share']:.0%}")
            if horse["value"] is not None and horse["value"] >= VALUE_ODDS and horse["odds"]:
                reasons.append(f"chans {horse['p']:.0%} mot odds {horse['odds']:.1f}")
            if reasons:
                out.append({"leg": tip.leg, **horse, "reason": "; ".join(reasons)})
    out.sort(key=lambda h: (h["pool_value"] or h["value"] or 0) * h["p"], reverse=True)
    return out[:limit]


def tips_summary(scored: pd.DataFrame, *, game_type: str, budget: float, mode: str = "prob") -> dict:
    tips = leg_tips(scored)
    system = build_system(tips, game_type=game_type, budget=budget, mode=mode)
    return {
        "system": system,
        "spikes": spikes(tips),
        "value_horses": value_horses(tips),
        "legs": [
            {
                "leg": t.leg,
                "race_id": t.race_id,
                "spike_level": t.spike_level,
                "spike_note": t.spike_note,
                "chosen": t.chosen,
                "reserves": t.reserves,
                "ranked": t.ranked[:6],
            }
            for t in tips
        ],
    }


__all__ = [
    "ROW_PRICE",
    "LegTip",
    "build_system",
    "correct_distribution",
    "leg_tips",
    "spikes",
    "tips_summary",
    "value_horses",
]
