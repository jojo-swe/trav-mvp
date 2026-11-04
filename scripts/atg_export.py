#!/usr/bin/env python3
"""Exportera kuponger till ATG: text att klistra in och XML för Filinlämning.

ATG:s Filinlämning (atg.se/spel/reducerat → lämna fil, inloggad) läser XML
enligt ATG File Betting XSD (senaste versionen):
https://static-content.prod.c1.atg.cloud/filebet-schema/latest/atg_filebetting.xsd

En kupong i filen är ett system: varje avdelning har `marks`, en sträng
med "0"/"1" per startnummer från 1. V3 och V4 har alltid 20 tecken, övriga
15-20. Reserver anges med r1/r2. Bankod (trackcode) krävs för V3, V4, V5,
V85 och V86. Filen lämnas in av användaren själv. Det här verktyget skickar
aldrig något till ATG.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from xml.sax.saxutils import quoteattr

SCHEMA_URL = "https://static-content.prod.c1.atg.cloud/filebet-schema/latest/atg_filebetting.xsd"
SCHEMA_VERSION = "ATG File Betting XSD ver 1.8"

# legs, XML-element, marks-bredd (fast 20 eller 15-20), trackcode: "required"/"optional"/None
XML_SPECS: dict[str, dict] = {
    "V86": {"legs": 8, "element": "v86Coupon", "fixed_width": None, "trackcode": "required"},
    "V85": {"legs": 8, "element": "v85Coupon", "fixed_width": None, "trackcode": "required"},
    "V75": {"legs": 7, "element": "v75Coupon", "fixed_width": None, "trackcode": "optional"},
    "GS75": {"legs": 7, "element": "gs75Coupon", "fixed_width": None, "trackcode": "optional"},
    "V65": {"legs": 6, "element": "v65Coupon", "fixed_width": None, "trackcode": "optional"},
    "V64": {"legs": 6, "element": "v64Coupon", "fixed_width": None, "trackcode": "optional"},
    "V5": {"legs": 5, "element": "v5Coupon", "fixed_width": None, "trackcode": "required"},
    "V4": {"legs": 4, "element": "v4Coupon", "fixed_width": 20, "trackcode": "required"},
    "V3": {"legs": 3, "element": "v3Coupon", "fixed_width": 20, "trackcode": "required"},
    "DD": {"legs": 2, "element": "DDCoupon", "fixed_width": None, "trackcode": None},
    "LD": {"legs": 2, "element": "LDCoupon", "fixed_width": None, "trackcode": None},
}
DD_STAKES = (5, 10, 20, 30, 40, 50, 100, 200, 500, 1000)

_LEG_RE = re.compile(r"^\s*(\d+)\s*:\s*([\d\s,/]+?)\s*$")


class ExportError(ValueError):
    """Kupongen går inte att exportera (fel antal avdelningar, för högt nummer …)."""


@dataclass
class Coupon:
    """En kupong: avdelning → markerade startnummer, plus valfria reserver."""

    legs: list[tuple[int, list[int]]]
    reserves: dict[int, list[int]] = field(default_factory=dict)

    @property
    def n_rows(self) -> int:
        total = 1
        for _, numbers in self.legs:
            total *= max(len(numbers), 1)
        return total

    def notation(self) -> str:
        return format_coupon(self.legs)


def parse_coupon(text: str) -> list[tuple[int, list[int]]]:
    """Läs `1:3-2:4/7-3:1` (verktygets notation) till [(1,[3]),(2,[4,7]),(3,[1])].

    Tål även kommatecken mellan hästar (`2:4,7`) och mellanslag mellan
    avdelningar (`1:3 2:4,7`).
    """
    if not text or not str(text).strip():
        raise ExportError("Tom kupong.")
    raw = str(text).strip()
    # Avdelningar avgränsas av "-" eller blanksteg före "<nr>:".
    parts = re.split(r"\s*-\s*|\s+(?=\d+\s*:)", raw)
    legs: list[tuple[int, list[int]]] = []
    seen: set[int] = set()
    for part in parts:
        if not part.strip():
            continue
        match = _LEG_RE.match(part)
        if not match:
            raise ExportError(f"Kan inte läsa avdelningen '{part}'. Väntat format: 1:3/5-2:4.")
        leg = int(match.group(1))
        if leg in seen:
            raise ExportError(f"Avdelning {leg} förekommer två gånger.")
        seen.add(leg)
        numbers = sorted({int(n) for n in re.split(r"[\s,/]+", match.group(2)) if n})
        if not numbers:
            raise ExportError(f"Avdelning {leg} saknar hästar.")
        legs.append((leg, numbers))
    legs.sort(key=lambda item: item[0])
    return legs


def format_coupon(legs: list[tuple[int, list[int]]]) -> str:
    return "-".join(f"{leg}:{'/'.join(str(n) for n in numbers)}" for leg, numbers in legs)


def _check(legs: list[tuple[int, list[int]]], game_type: str, width: int = 20) -> None:
    spec = XML_SPECS.get(game_type.upper())
    expected = spec["legs"] if spec else None
    if expected is not None:
        got = [leg for leg, _ in legs]
        if got != list(range(1, expected + 1)):
            raise ExportError(
                f"{game_type} har {expected} avdelningar, kupongen har {got}. Ingen fil skrivs."
            )
    for leg, numbers in legs:
        for number in numbers:
            if number < 1 or number > width:
                raise ExportError(
                    f"Avdelning {leg}: startnummer {number} ligger utanför 1-{width}."
                )


def marks_string(numbers: list[int], width: int = 15) -> str:
    """[2, 4, 11] → '010100000010000'."""
    chosen = set(numbers)
    return "".join("1" if index in chosen else "0" for index in range(1, width + 1))


# ---------- text att klistra in ----------


def to_paste_text(legs: list[tuple[int, list[int]]], game_type: str = "") -> str:
    """Läsbar lista, en avdelning per rad. Bra att ha bredvid ATG:s kupong."""
    lines = [f"{game_type} {format_coupon(legs)}".strip()]
    for leg, numbers in legs:
        lines.append(f"Avd {leg}: {', '.join(str(n) for n in numbers)}")
    return "\n".join(lines) + "\n"


def to_single_rows(legs: list[tuple[int, list[int]]], limit: int = 100_000) -> list[str]:
    """Systemet utskrivet som enkelrader, `3,4,6,1,…` (en rad per kombination)."""
    from itertools import product

    total = 1
    for _, numbers in legs:
        total *= len(numbers)
    if total > limit:
        raise ExportError(f"Systemet har {total} rader, mer än gränsen {limit}.")
    return [",".join(str(n) for n in combo) for combo in product(*(nums for _, nums in legs))]


# ---------- XML för ATG Filinlämning ----------


def crc16_arc(data: bytes) -> int:
    """CRC-16/ARC (poly 0xA001 reflekterad, init 0). crc16_arc(b"123456789") == 0xBB3D."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def atg_filename(xml: str, game_type: str, date: str, prefix: str = "trav-mvp") -> str:
    """Filnamn med CRC16 före .xml. ATG varnar enligt uppgift om summan saknas."""
    crc = crc16_arc(xml.encode("utf-8"))
    return f"{prefix}_{game_type.upper()}_{date}_{crc:04X}.xml"


def _width(spec: dict, coupons: list[Coupon]) -> int:
    if spec["fixed_width"]:
        return spec["fixed_width"]
    highest = max((n for c in coupons for _, nums in c.legs for n in nums), default=1)
    return 15 if highest <= 15 else 20


def to_atg_xml(
    coupons: list[Coupon],
    *,
    game_type: str,
    date: str,
    trackcode: int | None = None,
    betmultiplier: int = 1,
    stake: int = 10,
    product: str = "trav-mvp",
    version: str = "1",
    now: datetime | None = None,
) -> str:
    """Bygg en XML-fil som ATG:s Filinlämning läser.

    coupons: ett eller flera system. Varje Coupon blir ett <...Coupon>-element.
    date: tävlingsdagen YYYY-MM-DD.
    trackcode: ATG:s numeriska bankod (krävs för V3, V4, V5, V85, V86).
    stake: insats per kombination för DD/LD i kronor.
    """
    key = game_type.upper()
    spec = XML_SPECS.get(key)
    if spec is None:
        raise ExportError(f"{game_type} kan inte exporteras till ATG-fil.")
    if not coupons:
        raise ExportError("Inga kuponger att exportera.")
    if len(coupons) > 9999:
        raise ExportError("ATG-filen rymmer högst 9999 kuponger.")
    if not (1 <= int(betmultiplier) <= 100):
        raise ExportError(f"Ogiltig multiplikator {betmultiplier} (1-100).")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date or "")):
        raise ExportError(f"Ogiltigt datum '{date}', väntat YYYY-MM-DD.")
    track_ok = trackcode is not None and 1 <= int(trackcode) <= 99
    if spec["trackcode"] == "required" and not track_ok:
        raise ExportError(f"{key} kräver ATG:s bankod (1-99) i filen.")
    if key in ("DD", "LD") and stake not in DD_STAKES:
        raise ExportError(f"Ogiltig insats {stake} kr. Välj en av {DD_STAKES}.")

    width = _width(spec, coupons)
    now = now or datetime.now()
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            '<issuer xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            f'xsi:noNamespaceSchemaLocation="{SCHEMA_URL}" '
            f"company={quoteattr(product)} product={quoteattr(product)} "
            f"version={quoteattr(version)} "
            f'createddate="{now:%Y-%m-%d}" createdtime="{now:%H:%M:%S}" '
            f'schemaversion="{SCHEMA_VERSION}">'
        ),
        "  <betcoupons>",
    ]
    for index, coupon in enumerate(coupons, start=1):
        _check(coupon.legs, key, width)
        attrs = [f'couponid="{index}"', f'date="{date}"']
        if spec["trackcode"] and track_ok:
            attrs.append(f'trackcode="{int(trackcode)}"')
        if key in ("DD", "LD"):
            (_, first), (_, second) = coupon.legs
            attrs.append(f'marks1="{marks_string(first, width)}"')
            attrs.append(f'marks2="{marks_string(second, width)}"')
            attrs.append(f'stake="{int(stake)}"')
            out.append(f"    <{spec['element']} {' '.join(attrs)}/>")
            continue
        if int(betmultiplier) != 1:
            attrs.append(f'betmultiplier="{int(betmultiplier)}"')
        out.append(f"    <{spec['element']} {' '.join(attrs)}>")
        for leg, numbers in coupon.legs:
            leg_attrs = [f'legno="{leg}"', f'marks="{marks_string(numbers, width)}"']
            reserves = [r for r in coupon.reserves.get(leg, []) if r not in numbers][:2]
            for slot, reserve in zip(("r1", "r2"), reserves):
                if 1 <= reserve <= 20:
                    leg_attrs.append(f'{slot}="{reserve}"')
            out.append(f"      <leg {' '.join(leg_attrs)}/>")
        out.append(f"    </{spec['element']}>")
    out += ["  </betcoupons>", "</issuer>"]
    return "\n".join(out) + "\n"


def xml_supported(game_type: str) -> bool:
    return str(game_type).upper() in XML_SPECS


def extension_payload(
    legs: list[tuple[int, list[int]]],
    *,
    game_type: str,
    game_id: str = "",
    date: str = "",
    reserves: dict[int, list[int]] | None = None,
    race_ids: dict[int, str] | None = None,
    trackcode: int | None = None,
) -> dict:
    """JSON som webbläsartillägget läser (kopieras som text eller laddas som fil).

    race_id per avdelning låter tillägget kontrollera att rätt lopp är öppet
    på ATG-sidan innan något markeras.
    """
    return {
        "kind": "trav-mvp-coupon",
        "version": 1,
        "game_type": game_type.upper(),
        "game_id": game_id,
        "date": date,
        "trackcode": trackcode,
        "notation": format_coupon(legs),
        "legs": [
            {
                "leg": leg,
                "numbers": numbers,
                "reserves": (reserves or {}).get(leg, []),
                "race_id": (race_ids or {}).get(leg, ""),
            }
            for leg, numbers in legs
        ],
    }
