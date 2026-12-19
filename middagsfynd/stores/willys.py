"""Willys (Axfood). Använder sajtens öppna sök-API som hemsidan själv anropar."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone

import requests

from ..models import Location, Price, StoreRef
from ..catalog import open_now
from .base import StoreAdapter, register
from .katalog import match

BASE = "https://www.willys.se"
HEADERS = {"Accept": "application/json", "User-Agent": "Middagsfynd-bot/1.0 (+https://github.com/leaskeg/middagsfynd)"}
STHLM = timezone(timedelta(hours=1))


def _promo_value(p) -> float | None:
    v = p.get("price")
    if isinstance(v, dict):
        v = v.get("value")
    return float(v) if isinstance(v, (int, float)) else None


def _date(ms) -> str | None:
    return datetime.fromtimestamp(ms / 1000, STHLM).date().isoformat() if ms else None


def price_product(prod: dict, count: int, kg: float | None) -> Price:
    """Pris för en förpackning. Willys anger kampanjpris per st (eller per kg för kilovaror),
    så "2 för 16 kr" blir 8 kr/st. Villkoret följer med till appen."""
    factor = count * (kg if prod.get("priceUnit") == "kr/kg" and kg else 1)
    line = (prod.get("productLine2") or "").replace("ca: ", "ca ")
    label = f"{prod['name']} {line}".strip()
    pr = Price(label=f"{count} × {label}" if count > 1 else label, ord=round(prod["priceValue"] * factor, 2))
    for p in prod.get("potentialPromotions") or []:
        v = _promo_value(p)
        if v is None or v * factor >= pr.ord:
            continue
        val = round(v * factor, 2)
        field = "mem" if p.get("campaignType") == "LOYALTY" else "off"
        if getattr(pr, field) is None or val < getattr(pr, field):
            setattr(pr, field, val)
            pr.until = _date(p.get("validUntil"))
            pr.cond = p.get("conditionLabel") if (p.get("qualifyingCount") or 1) > 1 else None
    return pr


@register("willys")
class WillysAdapter(StoreAdapter):
    chain = "willys"
    member_program = "Willys Plus"
    member_badge = "Plus-pris"
    pause = 10  # sekunder mellan anrop – Crawl-delay i willys.se/robots.txt

    def _session(self) -> requests.Session:
        s = requests.Session()
        s.headers.update(HEADERS)
        s.get(BASE + "/", timeout=20)
        time.sleep(self.pause)
        sid = self.store.params.get("store_id")
        if sid:
            s.post(f"{BASE}/axfood/rest/store/activate",
                   params={"storeId": sid, "activelySelected": "true", "forceAsPickingStore": "false"}, timeout=20)
            time.sleep(self.pause)
        return s

    def _search(self, s, query):
        r = s.get(f"{BASE}/search", params={"q": query, "size": 15}, timeout=20)
        r.raise_for_status()
        return r.json().get("results") or []

    def prices(self, item_keys, base):
        products = json.load(open(os.path.join(self.data_dir, "willys_products.json"), encoding="utf-8"))
        out: dict[str, Price] = {}
        if self.catalog:  # sortimentet är redan hämtat, inga fler anrop behövs
            for key in item_keys:
                pr = match(self.catalog, products.get(key, []))
                if pr or key in base:
                    out[key] = pr or base[key]
            return out
        if not open_now("willys"):
            self.log("  Willys: sajten vill bara ha besök 04:00–08:45 UTC. Använder senast kända priser.")
            return {k: base[k] for k in item_keys if k in base}
        try:
            s = self._session()
        except requests.RequestException as e:
            self.log(f"  Willys: kunde inte ansluta ({e}). Använder senast kända priser.")
            return {k: base[k] for k in item_keys if k in base}
        cache: dict[str, list] = {}
        for key in item_keys:
            best = None
            for c in products.get(key, []):
                q = c["query"]
                if q not in cache:
                    try:
                        cache[q] = self._search(s, q)
                    except requests.RequestException:
                        cache[q] = []
                    time.sleep(self.pause)
                prod = next((p for p in cache[q] if p.get("name", "").startswith(c["name_starts"])
                             and c["line2_contains"] in (p.get("productLine2") or "")
                             and not p.get("outOfStock")), None)
                if prod:
                    pr = price_product(prod, c["count"], c.get("kg"))
                    if best is None or pr.best() < best.best():
                        best = pr
            if best:
                out[key] = best
            elif key in base:
                out[key] = base[key]
                self.log(f"  Willys: hittade inte '{key}', använder senast kända pris.")
        return out

    @classmethod
    def find_stores(cls, location: Location) -> list[StoreRef]:
        """Hittar Willys-butiker via ort. (Koordinater: lägg till avståndsfilter här i framtiden.)"""
        if not location.city:
            return []
        r = requests.get(f"{BASE}/axfood/rest/search/store", params={"q": location.city},
                         headers=HEADERS, timeout=20)
        r.raise_for_status()
        data = r.json()
        stores = data if isinstance(data, list) else data.get("results") or []
        return [StoreRef(id=f"willys-{s['storeId']}", adapter="willys", name="Willys",
                         label=s.get("name", "").replace("Willys ", ""), params={"store_id": s["storeId"]})
                for s in stores if s.get("storeId")]
