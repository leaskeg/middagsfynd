"""Känner igen ICA:s och Lidls erbjudanden som varor i recepten (regler i data/erbjudanden.json).

Hellre en vara för lite än fel vara: hela namnet måste stämma, och förpackningens storlek
räknas om till så många förpackningar som receptets mängd kräver.
"""
from __future__ import annotations

import json
import math
import os
import re
from ..models import Price
from .base import StoreAdapter, register

UNITS = {"kg": 1000, "g": 1, "l": 1000, "liter": 1000, "dl": 100, "cl": 10, "ml": 1}
SIZE = re.compile(r"(?:(\d+)\s?x\s?)?(\d+(?:[.,]\d+)?)(?:\s?-\s?\d+(?:[.,]\d+)?)?\s?(kg|g|liter|l|dl|cl|ml)\b", re.I)
PIECES = re.compile(r"(\d+)\s?(?:-\s?\d+\s?)?(?:-?pack|st|p)\b", re.I)


def load_rules(data_dir: str) -> dict:
    with open(os.path.join(data_dir, "erbjudanden.json"), encoding="utf-8") as f:
        r = json.load(f)
    r["fyll"] = set(r["fyll"])
    r["nej"] = re.compile(r["nej"])
    for v in r["varor"].values():
        v["rx"] = re.compile(v["re"])
    return r


def size(text: str) -> float | None:
    """Gram eller milliliter i en förpackning. Spann räknas från den minsta."""
    m = SIZE.search(text or "")
    return int(m.group(1) or 1) * float(m.group(2).replace(",", ".")) * UNITS[m.group(3).lower()] if m else None


def core(name: str, fyll: set) -> str:
    """'Ekologiska morötter i påse 1 kg' -> 'morötter'."""
    s = re.split(r"\.\s|\bursprung\b", name.lower())[0]
    s = SIZE.sub(" ", s)
    s = re.sub(r"(?<!\w)ca\b\.?|\d+([.,]\d+)?\s?%|(?<![\w-])\d+([.,]\d+)?(?![\w-])", " ", s)
    words = [w for w in re.split(r"[\s,]+", s) if w.strip(".!-")]
    return " ".join(w.strip("!.") for w in words if w.strip("!.") not in fyll)


def fits(row: list, rule: dict) -> float | None:
    """Hur många förpackningar (eller kilo) som behövs, eller None om storleken inte går att lita på."""
    name, detail, per_kg = row[0], row[1], row[2]
    if per_kg:
        if "g" not in rule:
            return rule["st"] * rule["kg"] if "kg" in rule else None
        pack = size(detail) or 0  # "Ca 1800 g" per kilo: man köper hela biten
        return None if pack > rule["g"] * 3 else max(rule["g"], pack) / 1000
    if "st" in rule:
        n = PIECES.search(f"{name} {detail}") if rule["st"] > 2 else None
        pack = size(f"{detail} {name}")
        if rule["st"] <= 2:  # frukt och grönt: en påse räcker, annars köps de styckvis
            return 1 if pack and "kg" in rule and pack >= rule["kg"] * rule["st"] * 1500 else rule["st"]
        return math.ceil(rule["st"] * .8 / int(n.group(1))) if n and int(n.group(1)) > 1 else None
    pack = size(detail) or size(name)
    if not pack or pack > rule["g"] * 3:
        return None
    return max(1, math.ceil(rule["g"] * .85 / pack))


def menu_prices(rows: list[list], rules: dict, start: str, end: str | None = None) -> dict[str, list]:
    """{vara: [etikett, ordinarie, erbjudande, medlemspris, t.o.m., villkor]} för erbjudanden som gäller från 'start'.

    rows: [namn, detalj, per kg, ordinarie, erbjudande, medlemspris, t.o.m., villkor, (från)]"""
    out, cores = {}, []
    rows = [[*r[:1], ", ".join(x for x in r[1].split(", ") if x.strip(" ,")), *r[2:]] for r in rows]
    for r in rows:
        if (r[6] and r[6] < start) or (end and len(r) > 8 and r[8] and r[8] > end):
            continue
        if r[3] and min(v for v in r[3:6] if v is not None) < r[3] * .2:  # orimligt lågt, t.ex. en kupong
            continue
        text = f"{r[0]} {r[1]}".lower()
        cores.append((core(r[0], rules["fyll"]), bool(rules["nej"].search(text)), r))
    for key, rule in rules["varor"].items():
        best = None
        for c, no, r in cores:
            if no and not rule.get("vego") or not rule["rx"].fullmatch(c) or rule.get("inte", "\0") in r[0].lower():
                continue
            n = fits(r, rule)
            if n is None:
                continue
            offer = min(v for v in (r[3], r[4], r[5]) if v is not None) * n
            if best and best[0] <= offer:
                continue
            regular, plain, member = (round(v * n, 2) if v is not None else None for v in r[3:6])
            if regular is None:  # inget ordinarie pris att jämföra med: visa priset som det är
                if plain is None:
                    continue
                regular, plain = plain, None
            label = ", ".join(x for x in (r[0], r[1]) if x)
            cond = r[7]
            if cond and len(r) > 8 and r[8] and r[8] <= start:  # gäller redan när veckan börjar
                cond = re.sub(r"(, )?från \d+/\d+$", "", cond) or None
            best = (offer, [f"{n} × {label}" if not r[2] and n > 1 else label, regular, plain, member, r[6], cond])
        if best:
            out[key] = best[1]
    return out


def to_price(t: list) -> Price:
    return Price(label=t[0], ord=t[1], off=t[2], mem=t[3], until=t[4], cond=t[5], source="erbjudande")


def lidl_row(p: dict) -> list:
    return [p["name"], p["line2"], int(p["kg"]), p["ord"], p["off"], p["mem"], p["until"], p["cond"], p.get("from")]


@register("lidl")
class LidlAdapter(StoreAdapter):
    """Bara veckans erbjudanden: Lidl visar inte sina vanliga priser på sajten."""
    chain = "lidl"
    member_program = "Lidl Plus"
    member_badge = "Lidl Plus"

    def prices(self, item_keys, base):
        start, end = self.week
        rows = [lidl_row(p) for p in self.catalog or [] if not re.search("husdjur|drycker|godis", p["cat"])]
        got = menu_prices(rows, load_rules(self.data_dir), start, end)
        self.log(f"  Lidl: {len(got)} av varorna i recepten")
        return {k: to_price(v) for k, v in got.items() if k in item_keys}
