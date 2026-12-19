"""Kör: python -m middagsfynd [--offline] [--monday 2026-12-28] [--config config.json]"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date, timedelta

from . import location as loc
from .models import Price
from .planner import plan_week
from .render import app_data, render
from .sources import get_source
from .stores import get_adapter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def next_monday(today: date) -> date:
    # Lör/sön: nästa vecka. Mån–fre: innevarande vecka.
    return today + timedelta(days=(7 - today.weekday()) % 7) if today.weekday() >= 5 else today - timedelta(days=today.weekday())


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="middagsfynd", description="Bygger veckans Middagsfynd.")
    ap.add_argument("--config", default=os.path.join(ROOT, "config.json"))
    ap.add_argument("--offline", action="store_true", help="Hämta inget från nätet, använd data/snapshot.json")
    ap.add_argument("--monday", help="Veckans måndag, YYYY-MM-DD (standard: kommande/innevarande)")
    ap.add_argument("--out", help="Mapp för den färdiga appen (standard: output_dir i config)")
    ap.add_argument("--plan", help="Egen meny: receptnycklar separerade med komma (hoppar över planeraren)")
    ap.add_argument("--android", action="store_true", help="Kopiera även appen till android/app/src/main/assets/www/")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    log = (lambda *x: None) if a.quiet else print

    cfg = load(a.config)
    data = os.path.join(ROOT, "data")
    items, recipes = load(os.path.join(data, "items.json")), load(os.path.join(data, "recipes.json"))
    base_all = load(os.path.join(data, "baspriser.json"))
    monday = date.fromisoformat(a.monday) if a.monday else next_monday(date.today())

    log(f"Middagsfynd – {monday.isoformat()}")
    stores = loc.resolve_stores(cfg, log)
    prices: dict[str, dict[str, Price]] = {}
    snapshot = load(os.path.join(data, "snapshot.json")) if a.offline else None
    for s in stores:
        adapter = get_adapter(s, data, log)
        if a.offline:
            prices[s.id] = {k: Price(**v, source="snapshot") for k, v in snapshot.get(s.id, {}).items()}
            continue
        base = {k: Price(label=v["label"], ord=v["ord"], source="baspris") for k, v in base_all.get(s.id, {}).items()}
        log(f"Hämtar {s.name} {s.label}…")
        prices[s.id] = adapter.prices(list(items), base)

    for src_cfg in cfg.get("offer_sources", []):
        prices = get_source(src_cfg, log).apply(prices, stores, loc.from_config(cfg))

    plan, flags = plan_week(recipes, prices, cfg, log)
    if a.plan:
        plan = [k.strip() for k in a.plan.split(",") if k.strip() in recipes]
    js = app_data(cfg, stores, items, recipes, prices, plan, flags, monday, date.today())
    out = a.out or os.path.join(ROOT, cfg.get("output_dir", "site"))
    path = render(os.path.join(ROOT, "web", "template.html"), os.path.join(ROOT, "web", "logo.svg"), js, out)
    with open(os.path.join(out, "data.json"), "w", encoding="utf-8") as f:
        json.dump({"monday": monday.isoformat(), "plan": plan,
                   "prices": {s: {k: p.asdict() for k, p in v.items()} for s, v in prices.items()}},
                  f, ensure_ascii=False, indent=1)

    # Spara färska ordinarie priser som nya baspriser (bra fallback nästa vecka)
    if not a.offline:
        for sid, per in prices.items():
            for k, p in per.items():
                if p.source == "live":
                    base_all.setdefault(sid, {})[k] = {"label": p.label, "ord": p.ord}
        with open(os.path.join(data, "baspriser.json"), "w", encoding="utf-8") as f:
            json.dump(base_all, f, ensure_ascii=False, indent=1)
    if a.android:
        import shutil
        dest = os.path.join(ROOT, "android", "app", "src", "main", "assets", "www")
        os.makedirs(dest, exist_ok=True)
        shutil.copy(path, os.path.join(dest, "index.html"))
        log(f"Kopierad till Android-appen: {dest}")
    log(f"Klar: {path}")
    return path


if __name__ == "__main__":
    main()
