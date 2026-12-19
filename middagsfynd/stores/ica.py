"""ICA. Veckans erbjudanden läses från ica.se/erbjudanden/<butik>/ (öppen sida).

Sidan släpper in skript som öppet säger vilka de är (se User-Agent), och robots.txt tillåter den.
ICA:s e-handel har en "är du människa"-kontroll och ska inte läsas automatiskt,
så ordinarie priser kommer från data/baspriser.json. Uppdatera den filen då och då
(eller koppla in en annan prissource i middagsfynd/sources/).
"""
from __future__ import annotations

import json
import os
import re

import requests

from ..models import Price
from .base import StoreAdapter, register

HEADERS = {"User-Agent": "Middagsfynd-bot/1.0 (+https://github.com/leaskeg/middagsfynd)"}
OFFER_START = re.compile(r'\{\s*"id"\s*:\s*"\d+"\s*,\s*"details"\s*:\s*\{')


def extract_offer_objects(html: str):
    """Plockar ut varje erbjudande-objekt ur sidans inbäddade JSON med en parentesräknare."""
    for m in OFFER_START.finditer(html):
        i, depth, in_str, esc = m.start(), 0, False, False
        while i < len(html):
            c = html[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        try:
            yield json.loads(re.sub(r":\s*undefined", ":null", html[m.start():i + 1]))
        except json.JSONDecodeError:
            continue


def _num(s) -> float | None:
    m = re.match(r"(\d+)(?:[,.:](\d+))?", (s or "").strip().replace(" ", ""))
    return float(m.group(1) + "." + (m.group(2) or "0")) if m else None


def parse_offer(o: dict) -> dict | None:
    pm, d = o.get("parsedMechanics") or {}, o.get("details") or {}
    store = (o.get("stores") or [{}])[0]
    regular = _num((store.get("regularPrice") or "").split("-")[0])
    info = d.get("mechanicInfo") or ""
    qty = pm.get("quantity") or 1
    price = None
    if pm.get("type") == "Standard" and pm.get("benefitType") == "FIXED":
        whole, cents = pm.get("value2") or "", pm.get("value3") or ""
        total = _num(f"{whole},{cents}" if cents else whole)
        if total is not None:
            price = total / qty if qty > 1 else total
    elif pm.get("benefitType") == "PERCOFF" and regular:
        pct = _num(pm.get("value2"))
        if pct:
            price = regular * (1 - pct / 100)
    if price is None:
        return None
    return {"name": d.get("name") or "", "brand": (d.get("brand") or "").split(".")[0],
            "pack": d.get("packageInformation") or "", "info": info, "unit_price": round(price, 2),
            "per_kg": "/kg" in (pm.get("value4") or "") or "kr/kg" in info, "qty": max(qty, 1),
            "regular": regular, "stammis": "Stammis" in (o.get("traits") or []),
            "until": (o.get("validTo") or "")[:10] or None}


def parse_offers(html: str) -> list[dict]:
    seen, out = set(), []
    for o in extract_offer_objects(html):
        if o.get("id") in seen:
            continue
        seen.add(o.get("id"))
        p = parse_offer(o)
        if p:
            out.append(p)
    return out


def match_offer(offers, rules, exclude) -> dict | None:
    best = None
    for r in rules:
        words, count, kg = r["words"], r["count"], r.get("kg")
        for o in offers:
            text = f"{o['name']} {o['brand']}".lower()
            if not all(w in text for w in words) or any(x in text for x in [*exclude, *r.get("not", [])]):
                continue
            if o["per_kg"] and not kg:
                continue
            f = count * (kg if o["per_kg"] else 1)
            label = f"{o['name']} {o['pack']}, {o['brand']}".replace(" ,", ",").strip(", ")
            cand = {"label": f"{count} × {label}" if count > 1 else label, "price": round(o["unit_price"] * f, 2),
                    "ord": round(o["regular"] * f, 2) if o["regular"] else None, "stammis": o["stammis"],
                    "until": o["until"], "cond": o["info"] if o["qty"] > 1 else None}
            if best is None or cand["price"] < best["price"]:
                best = cand
    return best


@register("ica")
class IcaAdapter(StoreAdapter):
    chain = "ica"
    member_program = "ICA Stammis"
    member_badge = "Stammispris"

    def fetch_html(self) -> str:
        r = requests.get(f"https://www.ica.se/erbjudanden/{self.store.params['slug']}/", headers=HEADERS, timeout=30)
        r.raise_for_status()
        return r.text

    def prices(self, item_keys, base, html: str | None = None):
        out = {k: Price(**{**base[k].asdict(), "source": "baspris"}) for k in item_keys if k in base}
        try:
            html = html if html is not None else self.fetch_html()
        except requests.RequestException as e:
            self.log(f"  ICA {self.store.label}: kunde inte hämta erbjudanden ({e}). Bara baspriser.")
            return out
        offers = parse_offers(html)
        self.log(f"  ICA {self.store.label}: {len(offers)} erbjudanden")
        rules = json.load(open(os.path.join(self.data_dir, "ica_offer_matching.json"), encoding="utf-8"))
        for k in item_keys:
            m = match_offer(offers, rules["items"].get(k, []), rules["exclude"])
            if not m:
                continue
            if k not in out:  # inget baspris: räkna med varan bara om erbjudandet visar ordinarie pris
                if not m["ord"]:
                    continue
                out[k] = Price(label=m["label"], ord=m["ord"], source="erbjudande")
            p = out[k]
            ord_ = m["ord"] or p.ord
            if m["price"] >= min(ord_, p.ord):
                continue
            new = Price(label=m["label"], ord=ord_, until=m["until"], cond=m["cond"], source="erbjudande")
            if m["stammis"]:
                new.mem = m["price"]
            else:
                new.off = m["price"]
            out[k] = new
        return out
