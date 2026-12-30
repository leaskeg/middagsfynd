"""Bygger appen (en fristående HTML-fil) från mallen i web/template.html."""
from __future__ import annotations

import base64
import json
import os
from datetime import date, timedelta

from .models import Price, StoreRef
from .planner import main_item

DAYS = ["Mån", "Tis", "Ons", "Tor", "Fre", "Lör", "Sön"]
MONTHS = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september",
          "oktober", "november", "december"]


# Det man kan vara "extra sugen på": råvara i receptet -> val i appen
CRAVINGS = {item: wish for wish, names in {
    "Kyckling": "kyck kfars lar klubba", "Kebab": "kebab", "Torsk": "torsk torskrygg", "Lax": "lax roktlax kallax",
    "Nötkött": "not burgare notgryta lovbiff",
    "Fläsk": "flask flaskfil bacon flaskgryta kassler kotlett karre sidflask revben",
    "Korv": "prins falu isterband chorizo grillkorv"}.items() for item in names.split()}


def cravings(recipe: dict) -> list[str]:
    if recipe["protein"] == "veg":
        return ["Vegetariskt"]
    return sorted({CRAVINGS[k] for k in recipe["need"] if k in CRAVINGS})


def week_dates(monday: date) -> list[list[str]]:
    return [[DAYS[i], (monday + timedelta(days=i)).isoformat()] for i in range(7)]


def week_label(monday: date) -> str:
    sun = monday + timedelta(days=6)
    wk = monday.isocalendar().week
    if monday.month == sun.month:
        return f"Vecka {wk} · {monday.day}–{sun.day} {MONTHS[sun.month - 1]}"
    return f"Vecka {wk} · {monday.day} {MONTHS[monday.month - 1]}–{sun.day} {MONTHS[sun.month - 1]}"


def info_lines(stores: list[StoreRef], prices: dict, fetched: date, monday: date) -> list[str]:
    lines = [f"Priserna hämtades {fetched.day} {MONTHS[fetched.month - 1]} {fetched.year}."]
    ends = sorted({p.until for s in prices.values() for p in s.values()
                   if p.until and (p.off is not None or p.mem is not None) and p.until < (monday + timedelta(days=6)).isoformat()})
    if ends:
        d = date.fromisoformat(ends[0])
        lines.append(f"Vissa erbjudanden slutar redan {d.day}/{d.month}. Varje erbjudande visar sitt slutdatum.")
    # Påstå bara att något är uppdaterat om det faktiskt hämtades den här veckan.
    src = {s.id: {p.source for p in prices.get(s.id, {}).values()} for s in stores}
    ica = [s for s in stores if s.chain == "ica" and "baspris" in src[s.id]]
    if ica:
        missing = [s for s in ica if "erbjudande" not in src[s.id]]
        if not missing:
            offers = "Veckans ICA-erbjudanden är uppdaterade."
        elif len(missing) == len(ica):
            offers = "Veckans ICA-erbjudanden är inte med."
        else:
            names = ", ".join(f"{s.name} {s.label}".strip() for s in missing)
            offers = f"Veckans erbjudanden är inte med för {names}."
        lines.append(f"ICA:s ordinarie priser är senast kända priser. {offers}")
    lines.append("Från ICA-butikerna och reklambladen (Coop, Tempo med flera) nära dig" + (" och Lidl" if any(s.chain == "lidl" for s in stores) else "") +
                 " räknas bara veckans erbjudanden. Resten av varorna räknas från den billigaste butiken som har dem.")
    if any(s.chain == "willys" and src[s.id] == {"baspris"} for s in stores):
        lines.append("Willys priser är senast kända priser, utan veckans erbjudanden.")
    lines += [s.note for s in stores if s.note]
    return lines


def app_data(cfg, stores, items, recipes, prices, plan, flags, monday, fetched, places=None, kost=None) -> str:
    stores_js = [{"id": s.id, "name": s.name, "label": s.label, "chain": s.chain,
                  "program": s.member_program, "badge": s.member_badge,
                  **({"ica": s.params["slug"][-7:]} if s.chain == "ica" and s.params.get("slug") else {}),
                  **({"geo": s.params["geo"]} if s.params.get("geo") else {})} for s in stores]
    items_js = {}
    for k, it in items.items():
        per = {s.id: prices[s.id][k].to_app() for s in stores if k in prices.get(s.id, {})}
        if per:  # appen klarar att en butik saknar en vara
            items_js[k] = {"n": it["name"], "u": it["unit"], "c": it["category"], "p": per}
    r_js = {k: {"t": r["title"], "m": r["minutes"], "tag": r["tag"], "offer": int(flags.get(k, False)),
                "need": r["need"], "ing": r["ingredients"], "st": r["steps"], "tip": r["tip"],
                "p": r["protein"], "h": main_item(r), "w": cravings(r), "l": int(r.get("lux", False))}
            for k, r in recipes.items() if all(n in items_js for n in r["need"])}
    plan = [k for k in plan if k in r_js]
    meta = {"key": f"middagsfynd-{monday.isoformat()}", "label": week_label(monday),
            "info": info_lines(stores, prices, fetched, monday),
            "brand": cfg.get("brand", {}), "area": (cfg.get("location") or {}).get("city") or "",
            "geo": [(cfg.get("location") or {}).get("lat") or 59.1955, (cfg.get("location") or {}).get("lon") or 17.6253],
            "site": cfg.get("site_url", ""),
            "portions": cfg.get("household", {}).get("portions", 3)}
    j = lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    return (f"const ALLSTORES={j(stores_js)};\nconst PLACES={j(places or {})};\nconst ITEMS={j(items_js)};\nconst RAW={j(r_js)};\nconst KOST={j({k: v for k, v in (kost or {}).items() if k != '_'})};\n"
            f"const WEEK={j(week_dates(monday))};\nconst DEF={j(plan)};\nconst META={j(meta)};\n")


def render(template_path: str, logo_path: str, data_js: str, out_dir: str) -> str:
    html = open(template_path, encoding="utf-8").read()
    logo = open(logo_path, encoding="utf-8").read()
    logo_uri = "data:image/svg+xml;base64," + base64.b64encode(logo.encode()).decode()
    data_js = data_js.replace("</", "<\\/")  # säkert att lägga i <script>
    html = html.replace("/*DATA*/", data_js).replace("__LOGO_URI__", logo_uri)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "index.html")
    open(path, "w", encoding="utf-8").write(html)
    open(os.path.join(out_dir, "logo.svg"), "w", encoding="utf-8").write(logo)
    return path
