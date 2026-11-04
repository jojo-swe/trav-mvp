#!/usr/bin/env python3
"""Spel på ett enskilt lopp: Vinnare, Plats, Tvilling, Komb, Trio och Top 7.

Modellen ger vinstchans per häst (summerar till 1 i loppet). Chansen för
en viss placeringsordning räknas med Harville med rabatt (Lo, Bacon-Shone
& Busche 1995): tvåan väljs bland resten med vikt p^λ2 och trean med p^λ3.
λ < 1 gör att favoriter inte överskattas på andra- och tredjeplats.

Spelformer (ATG):
  Vinnare   hästen vinner
  Plats     topp 3 om minst 7 startar, annars topp 2
  Tvilling  två hästar på plats 1 och 2 i valfri ordning
  Komb      etta och tvåa i rätt ordning
  Trio      etta, tvåa och trea i rätt ordning
  Top 7     de sju första i ordning (förslag, ingen fil)

ATG-fil finns för Komb, Trio och Tvilling. Vinnare, Plats och Top 7 lämnas
in på sidan.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

LAMBDA_2 = 0.81
LAMBDA_3 = 0.65
SINGLE_RACE_TYPES = ("VINNARE", "PLATS", "TVILLING", "KOMB", "TRIO", "TOP7")
# Lägsta insats per kombination i ATG:s filschema.
DEFAULT_STAKE = {"VINNARE": 10, "PLATS": 10, "TVILLING": 5, "KOMB": 5, "TRIO": 2, "TOP7": 10}
ALLOWED_STAKES = {
    "TVILLING": (5, 10, 20, 30, 40, 50, 100, 200, 500, 1000),
    "KOMB": (5, 10, 20, 30, 40, 50, 100, 200, 500, 1000),
    "TRIO": (2, 5, 10, 20, 30, 40, 50, 100, 200, 500),
}


@dataclass(frozen=True)
class Runner:
    number: int
    name: str
    p: float
    odds: float | None = None
    place_odds: float | None = None


def normalize_bet_type(text: str | None) -> str | None:
    key = str(text or "").strip().upper().replace(" ", "")
    aliases = {"WIN": "VINNARE", "V": "VINNARE", "PLACE": "PLATS", "P": "PLATS", "TOP-7": "TOP7"}
    key = aliases.get(key, key)
    return key if key in SINGLE_RACE_TYPES else None


def places_paid(field_size: int) -> int:
    return 3 if field_size >= 7 else 2


class FinishModel:
    """Sannolikheter för placeringar ur vinstchanser."""

    def __init__(self, runners: list[Runner], lam2: float = LAMBDA_2, lam3: float = LAMBDA_3):
        total = sum(max(r.p, 0.0) for r in runners) or 1.0
        self.runners = runners
        self.p = {r.number: max(r.p, 1e-9) / total for r in runners}
        self.w2 = {n: v ** lam2 for n, v in self.p.items()}
        self.w3 = {n: v ** lam3 for n, v in self.p.items()}
        self._sum2 = sum(self.w2.values())
        self._sum3 = sum(self.w3.values())

    def exacta(self, first: int, second: int) -> float:
        if first == second:
            return 0.0
        return self.p[first] * self.w2[second] / (self._sum2 - self.w2[first])

    def trifecta(self, first: int, second: int, third: int) -> float:
        if len({first, second, third}) < 3:
            return 0.0
        rest = self._sum3 - self.w3[first] - self.w3[second]
        return self.exacta(first, second) * self.w3[third] / rest

    def quinella(self, a: int, b: int) -> float:
        return self.exacta(a, b) + self.exacta(b, a)

    def top_k(self, number: int, k: int) -> float:
        numbers = list(self.p)
        if k <= 1:
            return self.p[number]
        if k == 2:
            return sum(self.exacta(number, o) + self.exacta(o, number) for o in numbers if o != number)
        total = 0.0
        for a, b in itertools.permutations([n for n in numbers if n != number], 2):
            total += self.trifecta(number, a, b) + self.trifecta(a, number, b) + self.trifecta(a, b, number)
        return total

    def order(self, k: int = 7) -> list[int]:
        """Mest sannolika ordning, en position i taget."""
        left = dict(self.p)
        out: list[int] = []
        lam = [1.0, LAMBDA_2] + [LAMBDA_3] * 10
        for pos in range(min(k, len(left))):
            weights = {n: v ** lam[pos] for n, v in left.items()}
            best = max(weights, key=weights.get)
            out.append(best)
            left.pop(best)
        return out


def _combos(bet: str, sets: list[list[int]]):
    if bet == "TVILLING":
        return [tuple(sorted(c)) for c in itertools.combinations(sets[0], 2)]
    return [c for c in itertools.product(*sets) if len(set(c)) == len(c)]


def _coverage(model: FinishModel, bet: str, sets: list[list[int]]) -> tuple[float, int]:
    combos = _combos(bet, sets)
    if bet == "TVILLING":
        return sum(model.quinella(a, b) for a, b in combos), len(combos)
    if bet == "KOMB":
        return sum(model.exacta(a, b) for a, b in combos), len(combos)
    return sum(model.trifecta(a, b, c) for a, b, c in combos), len(combos)


def build_combo_system(model: FinishModel, bet: str, *, budget: float, stake: float, max_per_pos: int = 8) -> dict:
    """Välj hästar per position girigt: mest täckning per krona inom budget."""
    ranked = sorted(model.p, key=model.p.get, reverse=True)
    if bet == "TVILLING":
        sets = [ranked[:2]]
    elif bet == "KOMB":
        sets = [[ranked[0]], [ranked[1]]]
    else:
        sets = [[ranked[0]], [ranked[1]], [ranked[2]]]
    while True:
        cover, n = _coverage(model, bet, sets)
        best = None
        for pos in range(len(sets)):
            if len(sets[pos]) >= max_per_pos:
                continue
            for horse in ranked:
                if horse in sets[pos]:
                    continue
                trial = [list(s) for s in sets]
                trial[pos].append(horse)
                new_cover, new_n = _coverage(model, bet, trial)
                if new_n * stake > budget + 1e-9 or new_n == n:
                    continue
                score = (new_cover - cover) / ((new_n - n) * stake)
                if best is None or score > best[0]:
                    best = (score, trial)
                break  # bästa kandidaten för positionen är nästa i rankningen
        if best is None or best[0] <= 0:
            break
        sets = best[1]
    cover, n = _coverage(model, bet, sets)
    return {
        "bet": bet,
        "positions": [sorted(s) for s in sets],
        "n_combinations": n,
        "stake": stake,
        "cost_sek": round(n * stake, 2),
        "p_hit": cover,
    }


def race_tips(runners: list[Runner], bet: str, *, budget: float = 100.0, stake: float | None = None) -> dict:
    """Förslag för en spelform i ett lopp."""
    bet = normalize_bet_type(bet) or "VINNARE"
    stake = float(stake or DEFAULT_STAKE[bet])
    model = FinishModel(runners)
    field = len(runners)
    by_p = sorted(runners, key=lambda r: r.p, reverse=True)
    out: dict = {"bet": bet, "field_size": field, "stake": stake}
    if bet == "VINNARE":
        rows = []
        for r in by_p:
            edge = r.p * r.odds if r.odds else None
            rows.append({"number": r.number, "name": r.name, "p": model.p[r.number], "odds": r.odds, "edge": edge})
        out["horses"] = rows
        out["favourite"] = rows[0]
        value = [h for h in rows if h["edge"] and h["edge"] >= 1.10 and h["p"] >= 0.08]
        out["value"] = value
        out["suggestion"] = value[0] if value else rows[0]
    elif bet == "PLATS":
        k = places_paid(field)
        rows = []
        for r in by_p:
            pp = model.top_k(r.number, k)
            edge = pp * r.place_odds if r.place_odds else None
            rows.append({"number": r.number, "name": r.name, "p_place": pp, "place_odds": r.place_odds, "edge": edge})
        rows.sort(key=lambda h: h["p_place"], reverse=True)
        out["places_paid"] = k
        out["horses"] = rows
        value = [h for h in rows if h["edge"] and h["edge"] >= 1.08]
        out["value"] = value
        out["suggestion"] = value[0] if value else rows[0]
    elif bet == "TOP7":
        order = model.order(7)
        names = {r.number: r.name for r in runners}
        out["order"] = [{"position": i + 1, "number": n, "name": names[n]} for i, n in enumerate(order)]
    else:
        if bet in ALLOWED_STAKES and stake not in ALLOWED_STAKES[bet]:
            raise ValueError(f"Insatsen {stake:g} kr är inte tillåten för {bet}. Välj {ALLOWED_STAKES[bet]}.")
        system = build_combo_system(model, bet, budget=budget, stake=stake)
        out["system"] = system
        if bet == "TVILLING":
            pairs = sorted(
                ((a, b, model.quinella(a, b)) for a, b in itertools.combinations(model.p, 2)),
                key=lambda t: t[2], reverse=True,
            )[:5]
            out["top"] = [{"combo": [a, b], "p": p} for a, b, p in pairs]
        elif bet == "KOMB":
            pairs = sorted(
                ((a, b, model.exacta(a, b)) for a, b in itertools.permutations(model.p, 2)),
                key=lambda t: t[2], reverse=True,
            )[:5]
            out["top"] = [{"combo": [a, b], "p": p} for a, b, p in pairs]
        else:
            best = sorted(
                ((c, model.trifecta(*c)) for c in itertools.permutations([r.number for r in by_p[:8]], 3)),
                key=lambda t: t[1], reverse=True,
            )[:5]
            out["top"] = [{"combo": list(c), "p": p} for c, p in best]
    return out


def notation(tips: dict) -> str:
    """Kort text att klistra in eller läsa upp."""
    bet = tips["bet"]
    if bet in ("VINNARE", "PLATS"):
        s = tips["suggestion"]
        return f"{bet.title()}: #{s['number']} {s['name']}"
    if bet == "TOP7":
        return "Top 7: " + "-".join(str(o["number"]) for o in tips["order"])
    pos = tips["system"]["positions"]
    if bet == "TVILLING":
        return f"Tvilling: {','.join(map(str, pos[0]))} (alla par)"
    return f"{bet.title()}: " + " / ".join(",".join(map(str, p)) for p in pos)


def render(tips: dict, race_label: str = "") -> list[str]:
    bet = tips["bet"]
    lines = [f"{bet.title()} {race_label}".strip(), notation(tips)]
    if bet == "VINNARE":
        for h in tips["horses"][:6]:
            odds = f"odds {h['odds']:.2f}" if h["odds"] else "odds –"
            edge = f"  chans×odds {h['edge']:.2f}" if h["edge"] else ""
            lines.append(f"  #{h['number']:<2} {h['name']:<22} {h['p']:.0%}  {odds}{edge}")
    elif bet == "PLATS":
        lines.append(f"  Plats betalas för topp {tips['places_paid']}.")
        for h in tips["horses"][:6]:
            odds = f"platsodds {h['place_odds']:.2f}" if h["place_odds"] else ""
            lines.append(f"  #{h['number']:<2} {h['name']:<22} plats {h['p_place']:.0%}  {odds}")
    elif bet == "TOP7":
        for o in tips["order"]:
            lines.append(f"  {o['position']}. #{o['number']} {o['name']}")
    else:
        s = tips["system"]
        lines.append(
            f"  {s['n_combinations']} kombinationer × {s['stake']:g} kr = {s['cost_sek']:.0f} kr, "
            f"träffchans {s['p_hit']:.1%}"
        )
        for t in tips.get("top", []):
            lines.append(f"  {'-'.join(map(str, t['combo']))}: {t['p']:.1%}")
    return lines


def to_xml_coupon(tips: dict, *, couponid: int, date: str, trackcode: int, raceno: int) -> str:
    """Ett <kombCoupon>, <trioCoupon> eller <tvillingCoupon> för ATG-filen."""
    from atg_export import marks_string

    bet = tips["bet"]
    system = tips["system"]
    width = 15 if max(n for p in system["positions"] for n in p) <= 15 else 20
    attrs = [f'couponid="{couponid}"', f'date="{date}"', f'trackcode="{int(trackcode)}"', f'raceno="{int(raceno)}"']
    pos = system["positions"]
    if bet == "TVILLING":
        attrs.append(f'marks="{marks_string(pos[0], width)}"')
        element = "tvillingCoupon"
    elif bet == "KOMB":
        attrs += [f'marks1st="{marks_string(pos[0], width)}"', f'marks2nd="{marks_string(pos[1], width)}"']
        element = "kombCoupon"
    elif bet == "TRIO":
        attrs += [
            f'marks1st="{marks_string(pos[0], width)}"',
            f'marks2nd="{marks_string(pos[1], width)}"',
            f'marks3rd="{marks_string(pos[2], width)}"',
        ]
        element = "trioCoupon"
    else:
        raise ValueError(f"{bet} kan inte lämnas som fil.")
    attrs.append(f'stake="{int(system["stake"])}"')
    return f"    <{element} {' '.join(attrs)}/>"


def to_atg_xml(tips: dict, *, date: str, trackcode: int, raceno: int) -> str:
    from datetime import datetime

    from atg_export import SCHEMA_URL, SCHEMA_VERSION

    if not (1 <= int(raceno) <= 15):
        raise ValueError("Loppnummer måste vara 1-15.")
    if not (1 <= int(trackcode) <= 99):
        raise ValueError("Bankod måste vara 1-99.")
    now = datetime.now()
    return "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            (
                '<issuer xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
                f'xsi:noNamespaceSchemaLocation="{SCHEMA_URL}" company="trav-mvp" product="trav-mvp" '
                f'version="1" createddate="{now:%Y-%m-%d}" createdtime="{now:%H:%M:%S}" '
                f'schemaversion="{SCHEMA_VERSION}">'
            ),
            "  <betcoupons>",
            to_xml_coupon(tips, couponid=1, date=date, trackcode=trackcode, raceno=raceno),
            "  </betcoupons>",
            "</issuer>",
        ]
    ) + "\n"


def runners_from_scored(group) -> list[Runner]:
    """Från en scorad startlista (pandas) för ett lopp."""
    out = []
    for row in group.itertuples():
        odds = getattr(row, "final_odds", None)
        try:
            odds = float(odds) if odds and float(odds) >= 1 else None
        except (TypeError, ValueError):
            odds = None
        place = getattr(row, "plats_odds_min", None)
        try:
            place = float(place) if place and float(place) >= 1 else None
        except (TypeError, ValueError):
            place = None
        out.append(Runner(int(row.start_number), str(row.horse_name), float(row.model_p), odds, place))
    return out
