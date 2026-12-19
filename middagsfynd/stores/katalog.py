"""Hemköp och City Gross: priserna plockas ur det sortiment som redan hämtats till fliken Sök."""
from __future__ import annotations

import json
import os
import re

from ..models import Price
from .base import StoreAdapter, register


def _words(s: str) -> list[str]:
    return [w for w in re.split(r"[\s,]+", s.lower()) if w]


def to_price(p: dict, count: int, kg: float | None) -> Price:
    """Katalogvara -> pris för det receptet räknar med (count förpackningar, eller kg kilo)."""
    f = count * (kg if p["kg"] and kg else 1)
    label = f"{p['name']} {p['line2']}".strip()
    pr = Price(label=f"{count} × {label}" if count > 1 else label, ord=round(p["ord"] * f, 2), until=p["until"], cond=p["cond"])
    for field in ("off", "mem"):
        if p[field] is not None:
            setattr(pr, field, round(p[field] * f, 2))
    return pr


def share_names(catalogs: dict[str, list[dict]]) -> None:
    """Samma vara (samma kod) heter olika i olika kedjor. Låt varje kedja kännas igen på alla namnen."""
    names: dict[str, set] = {}
    for products in catalogs.values():
        for p in products:
            names.setdefault(p["code"], set()).add((p["name"], p["line2"]))
    for products in catalogs.values():
        for p in products:
            p["alt"] = sorted(names[p["code"]] - {(p["name"], p["line2"])})


def _fits(name: str, line2: str, rule: dict, want: set) -> bool:
    return name.lower().startswith(rule["name_starts"].lower()) and (
        rule["line2_contains"].lower() in line2.lower() or want <= set(_words(line2)))


def match(catalog: list[dict], rules: list[dict]) -> Price | None:
    """Billigaste varan som passar någon av reglerna i data/willys_products.json."""
    best = None
    for c in rules:
        want = set(_words(c["line2_contains"]))
        for p in catalog:
            if not any(_fits(name, line2, c, want) for name, line2 in [(p["name"], p["line2"]), *p.get("alt", [])]):
                continue
            pr = to_price(p, c["count"], c.get("kg"))
            if best is None or pr.best() < best.best():
                best = pr
    return best


class CatalogAdapter(StoreAdapter):
    def prices(self, item_keys, base):
        with open(os.path.join(self.data_dir, "willys_products.json"), encoding="utf-8") as f:
            rules = json.load(f)
        own = os.path.join(self.data_dir, f"{self.name}_products.json")  # kedjans egna namn på samma varor
        if os.path.exists(own):
            with open(own, encoding="utf-8") as f:
                for k, extra in json.load(f).items():
                    rules[k] = rules.get(k, []) + extra
        if not self.catalog:
            self.log(f"  {self.store.name}: inget sortiment den här gången. Använder senast kända priser.")
            return {k: base[k] for k in item_keys if k in base}
        out, missing = {}, []
        for k in item_keys:
            pr = match(self.catalog, rules.get(k, []))
            if pr:
                out[k] = pr
            else:
                missing.append(k)
                if k in base:
                    out[k] = base[k]
        self.log(f"  {self.store.name}: {len(item_keys) - len(missing)} av {len(item_keys)} varor" + (f", saknar {', '.join(missing)}" if missing else ""))
        return out


@register("hemkop")
class HemkopAdapter(CatalogAdapter):
    chain = "hemkop"
    member_program = "Klubb Hemköp"
    member_badge = "Klubbpris"


@register("citygross")
class CityGrossAdapter(CatalogAdapter):
    chain = "citygross"
    member_program = "City Gross Prio"
    member_badge = "Prio-pris"
