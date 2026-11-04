#!/usr/bin/env python3
"""Reducerade system: samma villkor som ATG:s reduceringsverktyg.

Ett reducerat system tar ett vanligt system (t.ex. 2×3×1×4×…) och behåller
bara de rader som uppfyller villkor. Det blir billigare, men du kan missa
vinnarraden även om alla vinnare finns i systemet.

Villkor:
  ABC         varje häst märks A, B eller C. Regler som "A>=5,C<=1" betyder
              minst fem A-hästar och högst en C-häst på varje rad.
  Utgång      en utgångshäst per avdelning (modellens etta). Raden måste ha
              minst/högst så många utgångshästar.
  Poäng       varje häst får poäng (standard: chans i procent). Radens summa
              ska ligga i ett intervall.
  Utdelning   streckindex = 1 / produkten av radens streck. Låga värden är
              favoritrader som ger liten utdelning, höga är skrällrader.

Raderna komprimeras till så få kuponger som möjligt (exakt, ingen rad
läggs till) och exporteras som en ATG-fil med flera kuponger.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

MAX_ENUMERATE = 3_000_000
ATG_MAX_COUPONS = 9999


@dataclass(frozen=True)
class Horse:
    leg: int
    number: int
    p: float
    pool_share: float | None = None
    label: str = "B"
    points: int = 0
    base: bool = False


@dataclass
class Rules:
    abc: dict[str, tuple[int | None, int | None]] = field(default_factory=dict)
    min_base: int | None = None
    max_base: int | None = None
    points: tuple[float, float] | None = None
    payout: tuple[float, float] | None = None

    def active(self) -> bool:
        return bool(self.abc or self.min_base is not None or self.max_base is not None or self.points or self.payout)

    def describe(self) -> str:
        parts = []
        for label, (lo, hi) in sorted(self.abc.items()):
            if lo is not None and hi is not None and lo == hi:
                parts.append(f"{label}={lo}")
            else:
                if lo is not None:
                    parts.append(f"{label}>={lo}")
                if hi is not None:
                    parts.append(f"{label}<={hi}")
        if self.min_base is not None:
            parts.append(f"utgång>={self.min_base}")
        if self.max_base is not None:
            parts.append(f"utgång<={self.max_base}")
        if self.points:
            parts.append(f"poäng {self.points[0]:g}-{self.points[1]:g}")
        if self.payout:
            parts.append(f"streckindex {self.payout[0]:g}-{self.payout[1]:g}")
        return ", ".join(parts) or "ingen reducering"


_RULE_RE = re.compile(r"^\s*([ABC])\s*(>=|<=|=)\s*(\d+)\s*$", re.I)


def parse_abc(text: str | None) -> dict[str, tuple[int | None, int | None]]:
    """'A>=5,C<=1,B=2' → {'A': (5, None), 'C': (None, 1), 'B': (2, 2)}."""
    rules: dict[str, list[int | None]] = {}
    for part in re.split(r"[,;\s]+", text or ""):
        if not part:
            continue
        match = _RULE_RE.match(part)
        if not match:
            raise ValueError(f"Kan inte läsa ABC-regeln '{part}'. Exempel: A>=5,C<=1")
        label, op, value = match.group(1).upper(), match.group(2), int(match.group(3))
        lo, hi = rules.get(label, [None, None])
        if op in (">=", "="):
            lo = value if lo is None else max(lo, value)
        if op in ("<=", "="):
            hi = value if hi is None else min(hi, value)
        rules[label] = [lo, hi]
    return {k: (v[0], v[1]) for k, v in rules.items()}


def parse_interval(text: str | None) -> tuple[float, float] | None:
    """'40-120' → (40.0, 120.0). Tomt → None."""
    if not text:
        return None
    match = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*[-–:]\s*(\d+(?:[.,]\d+)?)\s*$", str(text))
    if not match:
        raise ValueError(f"Intervallet '{text}' ska skrivas som 40-120.")
    lo, hi = (float(g.replace(",", ".")) for g in match.groups())
    if lo > hi:
        lo, hi = hi, lo
    return lo, hi


def auto_label(rank: int, p: float, top_p: float) -> str:
    """A = avdelningens etta och hästar nära den, B = rimliga, C = chansbud."""
    if rank == 0 or p >= 0.75 * top_p:
        return "A"
    if p >= 0.10:
        return "B"
    return "C"


def make_legs(
    system_legs: list[dict],
    ranked: dict[int, list[dict]],
    *,
    labels: dict[tuple[int, int], str] | None = None,
    points: dict[tuple[int, int], int] | None = None,
) -> list[list[Horse]]:
    """Bygg reduceringens hästar från systemets val och modellens rankning.

    system_legs: [{"leg": 1, "numbers": [3, 5]}, …]
    ranked: leg → hästar sorterade på chans, varje med start_number, p, pool_share.
    """
    out: list[list[Horse]] = []
    for leg in system_legs:
        horses = ranked[leg["leg"]]
        top_p = horses[0]["p"] if horses else 0.0
        base_number = horses[0]["start_number"] if horses else None
        chosen = [h for h in horses if h["start_number"] in set(leg["numbers"])]
        built = []
        for rank, horse in enumerate(chosen):
            key = (leg["leg"], horse["start_number"])
            built.append(
                Horse(
                    leg=leg["leg"],
                    number=horse["start_number"],
                    p=float(horse["p"]),
                    pool_share=horse.get("pool_share"),
                    label=(labels or {}).get(key) or auto_label(rank, float(horse["p"]), top_p),
                    points=int((points or {}).get(key, round(100 * float(horse["p"])))),
                    base=horse["start_number"] == base_number,
                )
            )
        out.append(built)
    return out


def _payout_log(horse: Horse) -> float | None:
    share = horse.pool_share
    if share is None or not (share > 0) or math.isnan(share):
        return None
    return -math.log(share)


def reduce_rows(legs: list[list[Horse]], rules: Rules) -> list[tuple[Horse, ...]]:
    """Alla rader i systemet som uppfyller villkoren (djupet först med beskärning)."""
    total = 1
    for horses in legs:
        total *= max(len(horses), 1)
    if total > MAX_ENUMERATE:
        raise ValueError(f"Grundsystemet har {total:,} rader, för många att reducera (max {MAX_ENUMERATE:,}).")
    n = len(legs)
    labels = sorted(rules.abc)
    # Största/minsta möjliga bidrag från resterande avdelningar, för beskärning.
    rest_label_max = [[0] * (n + 1) for _ in labels]
    for li, label in enumerate(labels):
        for i in range(n - 1, -1, -1):
            rest_label_max[li][i] = rest_label_max[li][i + 1] + (1 if any(h.label == label for h in legs[i]) else 0)
    rest_label_min = [[0] * (n + 1) for _ in labels]
    for li, label in enumerate(labels):
        for i in range(n - 1, -1, -1):
            rest_label_min[li][i] = rest_label_min[li][i + 1] + (1 if all(h.label == label for h in legs[i]) else 0)
    rest_base_max = [0] * (n + 1)
    rest_base_min = [0] * (n + 1)
    rest_pts_max = [0.0] * (n + 1)
    rest_pts_min = [0.0] * (n + 1)
    for i in range(n - 1, -1, -1):
        rest_base_max[i] = rest_base_max[i + 1] + (1 if any(h.base for h in legs[i]) else 0)
        rest_base_min[i] = rest_base_min[i + 1] + (1 if all(h.base for h in legs[i]) else 0)
        rest_pts_max[i] = rest_pts_max[i + 1] + max(h.points for h in legs[i])
        rest_pts_min[i] = rest_pts_min[i + 1] + min(h.points for h in legs[i])
    payout_log = None
    if rules.payout:
        payout_log = (math.log(max(rules.payout[0], 1e-12)), math.log(max(rules.payout[1], 1e-12)))
        logs = [[_payout_log(h) for h in horses] for horses in legs]
        if any(v is None for leg in logs for v in leg):
            raise ValueError("Streck saknas för någon häst. Utdelningsvillkoret kräver V-spelets streck.")
        rest_pay_max = [0.0] * (n + 1)
        rest_pay_min = [0.0] * (n + 1)
        for i in range(n - 1, -1, -1):
            rest_pay_max[i] = rest_pay_max[i + 1] + max(logs[i])
            rest_pay_min[i] = rest_pay_min[i + 1] + min(logs[i])

    out: list[tuple[Horse, ...]] = []
    row: list[Horse] = []

    def ok_partial(i: int, counts: list[int], base: int, pts: float, pay: float) -> bool:
        for li, label in enumerate(labels):
            lo, hi = rules.abc[label]
            if lo is not None and counts[li] + rest_label_max[li][i] < lo:
                return False
            if hi is not None and counts[li] + rest_label_min[li][i] > hi:
                return False
        if rules.min_base is not None and base + rest_base_max[i] < rules.min_base:
            return False
        if rules.max_base is not None and base + rest_base_min[i] > rules.max_base:
            return False
        if rules.points:
            if pts + rest_pts_max[i] < rules.points[0] or pts + rest_pts_min[i] > rules.points[1]:
                return False
        if payout_log:
            if pay + rest_pay_max[i] < payout_log[0] or pay + rest_pay_min[i] > payout_log[1]:
                return False
        return True

    def walk(i: int, counts: list[int], base: int, pts: float, pay: float) -> None:
        if not ok_partial(i, counts, base, pts, pay):
            return
        if i == n:
            out.append(tuple(row))
            return
        for horse in legs[i]:
            nxt = [c + (1 if horse.label == label else 0) for c, label in zip(counts, labels)]
            row.append(horse)
            walk(
                i + 1,
                nxt,
                base + (1 if horse.base else 0),
                pts + horse.points,
                pay + ((_payout_log(horse) or 0.0) if payout_log else 0.0),
            )
            row.pop()

    walk(0, [0] * len(labels), 0, 0.0, 0.0)
    return out


def compress(rows: list[tuple[Horse, ...]]) -> list[list[tuple[int, list[int]]]]:
    """Slå ihop rader till kuponger (system) utan att lägga till någon rad.

    Två kuponger som är lika i alla avdelningar utom en slås ihop i den
    avdelningen. Upprepas tills inget ändras.
    """
    if not rows:
        return []
    legs = [h.leg for h in rows[0]]
    coupons = {tuple(frozenset([h.number]) for h in row) for row in rows}
    changed = True
    while changed:
        changed = False
        for dim in range(len(legs)):
            groups: dict[tuple, set[int]] = {}
            for coupon in coupons:
                key = coupon[:dim] + coupon[dim + 1:]
                groups.setdefault(key, set()).update(coupon[dim])
            merged = {key[:dim] + (frozenset(nums),) + key[dim:] for key, nums in groups.items()}
            if len(merged) < len(coupons):
                coupons = merged
                changed = True
    ordered = sorted(coupons, key=lambda c: [sorted(x) for x in c])
    return [[(leg, sorted(nums)) for leg, nums in zip(legs, coupon)] for coupon in ordered]


def evaluate(legs: list[list[Horse]], rows: list[tuple[Horse, ...]]) -> dict:
    """Chans för alla rätt före och efter reducering."""
    full = 1.0
    for horses in legs:
        full *= sum(h.p for h in horses)
    kept = sum(math.prod(h.p for h in row) for row in rows)
    n_full = math.prod(len(h) for h in legs) if legs else 0
    pay = []
    for row in rows:
        shares = [h.pool_share for h in row]
        if all(s and s > 0 for s in shares):
            pay.append(1.0 / math.prod(shares))
    pay.sort()

    def q(f: float):
        return pay[min(len(pay) - 1, int(f * len(pay)))] if pay else None

    return {
        "n_full": n_full,
        "n_rows": len(rows),
        "p_all_correct_full": full,
        "p_all_correct": kept,
        "kept_share_of_chance": (kept / full) if full else 0.0,
        "payout_index_quantiles": {"10%": q(0.1), "50%": q(0.5), "90%": q(0.9)} if pay else {},
    }


def reduce_system(
    system_legs: list[dict],
    ranked: dict[int, list[dict]],
    rules: Rules,
    *,
    row_price: float,
    labels: dict[tuple[int, int], str] | None = None,
    points: dict[tuple[int, int], int] | None = None,
) -> dict:
    legs = make_legs(system_legs, ranked, labels=labels, points=points)
    rows = reduce_rows(legs, rules)
    coupons = compress(rows)
    stats = evaluate(legs, rows)
    return {
        "rules": rules.describe(),
        "row_price": row_price,
        "cost_sek": round(len(rows) * row_price, 2),
        "cost_full_sek": round(stats["n_full"] * row_price, 2),
        "coupons": coupons,
        "n_coupons": len(coupons),
        "too_many_coupons": len(coupons) > ATG_MAX_COUPONS,
        "labels": {f"{h.leg}:{h.number}": h.label for horses in legs for h in horses},
        **stats,
    }


def auto_reduce(
    build_system_fn,
    ranked: dict[int, list[dict]],
    *,
    budget: float,
    row_price: float,
    plain_p: float,
    factors: tuple[float, ...] = (1.5, 2.0, 3.0, 5.0, 8.0),
) -> dict | None:
    """Sök ett reducerat system inom budget som behåller mest vinstchans.

    build_system_fn(budget) ska returnera systemets avdelningar
    ([{"leg", "numbers"}, …]). Provar större grundsystem och ABC-/utgångs-
    regler, och returnerar bästa kandidat jämfört med ett vanligt system
    för samma pengar (plain_p). None om inget får plats.
    """
    best = None
    seen: set[tuple] = set()
    for factor in factors:
        legs = build_system_fn(budget * factor)
        key = tuple(tuple(leg["numbers"]) for leg in legs)
        if key in seen:
            continue
        seen.add(key)
        n_legs = len(legs)
        candidates = [Rules(abc={"A": (k, None)}) for k in range(max(1, n_legs - 4), n_legs)]
        candidates += [Rules(abc={"C": (None, c)}) for c in (0, 1, 2)]
        candidates += [
            Rules(abc={"A": (k, None), "C": (None, c)}) for k in range(max(1, n_legs - 4), n_legs) for c in (0, 1)
        ]
        candidates += [Rules(min_base=k) for k in range(max(1, n_legs - 4), n_legs)]
        for rules in candidates:
            try:
                result = reduce_system(legs, ranked, rules, row_price=row_price)
            except ValueError:
                continue
            if not result["n_rows"] or result["cost_sek"] > budget + 1e-9 or result["too_many_coupons"]:
                continue
            if best is None or result["p_all_correct"] > best["p_all_correct"]:
                best = {**result, "base_legs": legs, "base_budget": budget * factor}
    if best is None:
        return None
    best["plain_p_all_correct"] = plain_p
    best["better_than_plain"] = best["p_all_correct"] > plain_p * 1.0001
    return best
