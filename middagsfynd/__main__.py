"""Kör: python -m middagsfynd [--offline] [--monday 2026-12-28] [--config config.json]"""
from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import date, timedelta

import requests
from concurrent.futures import ThreadPoolExecutor

from . import catalog, flyers, location as loc
from .models import Price
from .planner import plan_week
from .render import app_data, render
from .sources import get_source
from .stores import get_adapter
from .stores.erbjudanden import load_rules, menu_prices
from .stores.katalog import share_names

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def next_monday(today: date) -> date:
    # Lör/sön: nästa vecka. Mån–fre: innevarande vecka.
    return today + timedelta(days=(7 - today.weekday()) % 7) if today.weekday() >= 5 else today - timedelta(days=today.weekday())


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def fetched_today(folder: str, chain: str) -> bool:
    """Byggs appen om samma dag läser vi inte kedjans sajt en gång till."""
    path = os.path.join(folder, f"{chain}.json")
    if not os.path.exists(path):
        return False
    old = load(path)  # med andra avdelningar än nu läses kedjan om. Äldre filer saknar "kat" och gjordes med Axfoods gamla lista
    kat = old.get("kat", catalog.AXFOOD_CATEGORIES if chain in ("willys", "hemkop") else catalog.categories(chain))
    return old["date"] == date.today().isoformat() and kat == catalog.categories(chain)


def cached_catalogs(folder: str, chains: list[str], today: date, fresh: dict, log) -> dict:
    """Sparar nya sortiment och fyller på med högst åtta dagar gamla för kedjor som inte svarade."""
    os.makedirs(folder, exist_ok=True)
    out = {}
    for c in chains:
        path = os.path.join(folder, f"{c}.json")
        if c in fresh:
            out[c] = fresh[c]
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"date": today.isoformat(), "kat": catalog.categories(c), "v": fresh[c]}, f, ensure_ascii=False)
        elif os.path.exists(path):
            old = load(path)
            if (today - date.fromisoformat(old["date"])).days <= 8:
                log(f"  Sök: använder {c} från {old['date']}.")
                # utgångna erbjudanden ska inte visas
                out[c] = [p if not p["until"] or p["until"] >= today.isoformat()
                          else {**p, "off": None, "mem": None, "until": None, "cond": None} for p in old["v"]]
    return out


def published(site: str, monday: date, log) -> dict:
    """Priserna i den version av samma vecka som redan ligger ute (för kedjor vi inte får läsa just nu)."""
    try:
        r = requests.get(site + "data.json", timeout=20)
        d = r.json() if r.ok else {}
    except (requests.RequestException, ValueError):
        return {}
    return d.get("prices", {}) if d.get("monday") == monday.isoformat() else {}


def write_ica(src: str, dest: str, index: list, rules: dict, week: tuple) -> None:
    """En fil per ICA-butik: v = alla erbjudanden (fliken Sök), m = priser för varorna i recepten (menyn)."""
    os.makedirs(dest, exist_ok=True)
    dump = lambda name, x: json.dump(x, open(os.path.join(dest, name), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    for row in index:
        d = load(os.path.join(src, f"{row[0]}.json"))
        dump(f"{row[0]}.json", {**d, "m": menu_prices(d["v"], rules, *week)})
    dump("index.json", index)


def cached_flyers(folder: str, places: dict, today: date, fetch_new: bool, log) -> list:
    """Butikerna med reklamblad. Att läsa dem tar en timme, så det görs i samma körning som de små ICA-butikerna och
    högst en gång om dagen. Annars används de senast lästa, om de är högst en vecka gamla."""
    path = os.path.join(folder, "index.json")
    old = load(path) if os.path.exists(path) else {"date": "2000-01-01", "v": []}
    recent = old["v"] if (today - date.fromisoformat(old["date"])).days <= 7 else []
    if not fetch_new or old["date"] == today.isoformat():
        return recent
    points = [(r[1], r[2]) for c in places.values() for r in c["stores"]]
    try:
        index = flyers.fetch(folder, points, log)
    except (requests.RequestException, RuntimeError, ValueError, KeyError) as e:
        log(f"  Reklamblad: kunde inte läsas ({e}).")
        index = []
    if len(index) < 100:  # hela landet har många fler butiker: något gick fel
        return recent
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"date": today.isoformat(), "v": index}, f, ensure_ascii=False)
    return index


def write_flyers(src: str, dest: str, index: list, rules: dict, week: tuple) -> None:
    """En fil per reklamblad, i samma form som ICA-butikernas: v = erbjudandena, m = priser för receptens varor."""
    os.makedirs(dest, exist_ok=True)
    dump = lambda name, x: json.dump(x, open(os.path.join(dest, name), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    for pid in {row[7] for row in index}:
        d = load(os.path.join(src, f"{pid}.json"))
        dump(f"{pid}.json", {**d, "m": menu_prices(d["v"], rules, *week)})
    dump("index.json", index)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="middagsfynd", description="Bygger veckans Middagsfynd.")
    ap.add_argument("--config", default=os.path.join(ROOT, "config.json"))
    ap.add_argument("--offline", action="store_true", help="Hämta inget från nätet, använd data/snapshot.json")
    ap.add_argument("--monday", help="Veckans måndag, YYYY-MM-DD (standard: kommande/innevarande)")
    ap.add_argument("--out", help="Mapp för den färdiga appen (standard: output_dir i config)")
    ap.add_argument("--plan", help="Egen meny: receptnycklar separerade med komma (hoppar över planeraren)")
    ap.add_argument("--android", action="store_true", help="Kopiera även appen till android/app/src/main/assets/www/")
    ap.add_argument("--no-search", action="store_true", help="Hoppa över sortimentet till fliken Sök")
    ap.add_argument("--cache", default=os.path.join(ROOT, ".cache"), help="Mapp för senast hämtade sortiment")
    ap.add_argument("--small-ica", action="store_true", help="Läs även ICA Supermarket, Nära och reklambladen (tar ungefär tre timmar)")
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
    site = cfg.get("site_url", "")
    places_path = os.path.join(data, "butiker.json")
    cats: dict[str, list] = {}
    ica_index, ica_dir = [], os.path.join(a.cache, "ica")
    flyer_index, flyer_dir = [], os.path.join(a.cache, "flyer")
    if not a.offline and not a.no_search:
        chains = cfg.get("search_chains", [])
        log("Hämtar sortiment till Sök (tar en stund, sajternas pauser följs)…")
        catalog.update_stores(places_path, chains, log)
        with ThreadPoolExecutor(max_workers=2) as ex:  # ICA och reklambladen läses samtidigt som de andra kedjorna
            formats = cfg.get("ica_formats", []) + (cfg.get("ica_small_formats", []) if a.small_ica else [])
            ica = ex.submit(catalog.fetch_ica, ica_dir, formats, log) if formats else None
            os.makedirs(flyer_dir, exist_ok=True)
            blad = ex.submit(cached_flyers, flyer_dir, load(places_path), date.today(), a.small_ica, log) if cfg.get("flyers") else None
            cats = cached_catalogs(a.cache, chains, date.today(), catalog.fetch_all([c for c in chains if not fetched_today(a.cache, c)], log), log)
            ica_index = ica.result() if ica else []
            flyer_index = blad.result() if blad else []
            share_names(cats)
    places = {c: v["stores"] for c, v in load(places_path).items()}
    prices: dict[str, dict[str, Price]] = {}
    snapshot = load(os.path.join(data, "snapshot.json")) if a.offline else None
    week = (max(monday, date.today()).isoformat() if not a.monday else monday.isoformat(), (monday + timedelta(days=6)).isoformat())
    for s in stores:
        adapter = get_adapter(s, data, log)
        if a.offline:
            prices[s.id] = {k: Price(**v, source="snapshot") for k, v in snapshot.get(s.id, {}).items()}
            continue
        base = {k: Price(label=v["label"], ord=v["ord"], source="baspris") for k, v in base_all.get(s.id, {}).items()}
        log(f"Hämtar {s.name} {s.label}…")
        adapter.catalog, adapter.week = cats.get(s.chain), week
        if not adapter.catalog and s.chain in catalog.CHAINS and not catalog.open_now(s.chain):
            old = published(site, monday, log).get(s.id)
            if old:
                log(f"  {s.name}: behåller veckans redan publicerade priser.")
                prices[s.id] = {k: Price(**v) for k, v in old.items() if k in items}
                continue
        prices[s.id] = adapter.prices(list(items), base)

    for src_cfg in cfg.get("offer_sources", []):
        prices = get_source(src_cfg, log).apply(prices, stores, loc.from_config(cfg))

    for per in prices.values():  # erbjudanden som slutar innan veckan börjar räknas inte
        for p in per.values():
            if p.until and p.until < week[0]:
                p.off = p.mem = p.until = p.cond = None

    here = loc.from_config(cfg)

    def near(s):  # menyn väljs efter butiker i närheten av orten i config.json
        spots = [s.params["geo"]] if s.params.get("geo") else [(p[1], p[2]) for p in places.get(s.chain, [])]
        return not here.has_coords or any(loc.distance_km((here.lat, here.lon), tuple(p)) <= 25 for p in spots)
    plan, flags = plan_week(recipes, {s.id: prices[s.id] for s in stores if near(s)} or prices, cfg, log)
    if a.plan:
        plan = [k.strip() for k in a.plan.split(",") if k.strip() in recipes]
    js = app_data(cfg, stores, items, recipes, prices, plan, flags, monday, date.today(), places, load(os.path.join(data, "kost.json")))
    out = a.out or os.path.join(ROOT, cfg.get("output_dir", "site"))
    path = render(os.path.join(ROOT, "web", "template.html"), os.path.join(ROOT, "web", "logo.svg"), js, out)
    with open(os.path.join(out, "data.json"), "w", encoding="utf-8") as f:
        json.dump({"monday": monday.isoformat(), "plan": plan,
                   "prices": {s: {k: p.asdict() for k, p in v.items()} for s, v in prices.items()}},
                  f, ensure_ascii=False, indent=1)
    with open(os.path.join(out, "vecka.json"), "w", encoding="utf-8") as f:  # appen läser den för att se om en ny vecka finns
        # och schemat i weekly.yml för att se vad som redan är gjort i dag
        json.dump({"vecka": monday.isoformat(), "byggd": date.today().isoformat(),
                   "willys": fetched_today(a.cache, "willys"), "sma_ica": bool(a.small_ica and ica_index)}, f)

    if cats:
        members = {s.chain: s.member_program for s in stores}
        with open(os.path.join(out, "sok.json"), "w", encoding="utf-8") as f:
            json.dump({**catalog.build_search(cats, date.today().isoformat(), members, ica_index), "flyer": flyer_index},
                      f, ensure_ascii=False, separators=(",", ":"))

        if ica_index:
            write_ica(ica_dir, os.path.join(out, "ica"), ica_index, load_rules(data), week)
    if flyer_index:
        write_flyers(flyer_dir, os.path.join(out, "flyer"), flyer_index, load_rules(data), week)

    # Spara färska ordinarie priser som nya baspriser (bra fallback nästa vecka)
    if not a.offline:
        for sid, per in prices.items():
            for k, p in per.items():
                if p.source == "live":
                    base_all.setdefault(sid, {})[k] = {"label": p.label, "ord": p.ord}
        with open(os.path.join(data, "baspriser.json"), "w", encoding="utf-8") as f:
            json.dump(base_all, f, ensure_ascii=False, indent=1)
    if a.android:
        dest = os.path.join(ROOT, "android", "app", "src", "main", "assets", "www")
        os.makedirs(dest, exist_ok=True)
        shutil.copy(path, os.path.join(dest, "index.html"))
        log(f"Kopierad till Android-appen: {dest}")
    log(f"Klar: {path}")
    return path


if __name__ == "__main__":
    main()
