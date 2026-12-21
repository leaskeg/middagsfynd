"""Sortiment för fliken Sök: kedjornas varor med pris, plus var butikerna ligger.

Willys, Hemköp och City Gross hör alla till Axfood och använder samma varukoder, så
samma vara slås ihop till en rad med pris per kedja. Priserna är kedjornas webbpriser
och kan skilja sig från en enskild butik. Lidl visar bara veckans erbjudanden på sin sajt.

Hänsyn till sajterna: en sida i taget, pauserna i robots.txt följs och Willys läses bara
under tiderna de ber om (Visit-time 04:00–08:45 UTC). Misslyckas en kedja utelämnas den,
och appen visar vilka kedjor som är med.
"""
from __future__ import annotations

import html
import json
import os
import re
import string
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import requests

HEADERS = {"Accept": "application/json", "User-Agent": "Middagsfynd-bot/1.0 (+https://github.com/leaskeg/middagsfynd)"}
STHLM = timezone(timedelta(hours=1))
PAGE = 100

AXFOOD_CATEGORIES = ["kott-fagel-och-chark", "frukt-och-gront", "mejeri-ost-och-agg", "skafferi", "fryst",
                     "brod-och-kakor", "fisk-och-skaldjur", "dryck", "vegetariskt", "fardigmat",
                     "godis-snacks-och-glass", "barn", "hem-och-hushall"]
# Willys döpte om tre avdelningar i december 2026 (Hemköp har kvar de gamla namnen). Hela listan finns på
# willys.se/leftMenu/categorytree. Tobak, apotek och kiosk läses aldrig.
WILLYS_CATEGORIES = ["kott-chark-och-fagel", "frukt-och-gront", "mejeri-ost-och-agg", "skafferi", "fryst",
                     "brod-och-kakor", "fisk-och-skaldjur", "dryck", "vegetariskt", "fardigmat",
                     "glass-godis-och-snacks", "barn", "hem-och-stad"]


def categories(chain: str) -> list:
    return {"citygross": CG_CATEGORIES, "lidl": LIDL_CATEGORIES, "willys": WILLYS_CATEGORIES}.get(chain, AXFOOD_CATEGORIES)
CG_CATEGORIES = [1493, 1448, 1503, 1507, 1511, 1502, 1515, 23453, 1508, 1510, 1509, 1504, 1505, 1506, 3473, 1501]
SKIP = ("ol-cider-och-vin", "öl", "cider", "alkoholfritt vin", "spel & leksaker", "elektronik", "bygg & säkerhet")
# Öl, vin, tobak och nikotin visas aldrig i appen (även lättvarianter, t.ex. vinglögg 2,2 %).
RESTRICTED = re.compile(r"\b((folk|stark|mellan|lätt|jul|påsk)?öl|cider|pilsner|ljus lager|ipa|"
                        r"(rött|vitt|rosé|mousserande|lätt) ?vin|vinglögg|snus\w*|\w*nikotin\w*|nicotine\w*|"
                        r"cigar\w*|tobak\w*|vape\w*|e-cig\w*)\b|glögg.*\b2[,.]\d+ ?%|\b2[,.]\d+ ?%.*glögg|lågalkohol", re.I)


def restricted(*text: str) -> bool:
    return bool(RESTRICTED.search(" ".join(t or "" for t in text)))


CHAINS = {
    "willys": {"name": "Willys", "base": "https://www.willys.se", "pause": 10, "hours": ((4, 0), (8, 45))},
    "hemkop": {"name": "Hemköp", "base": "https://www.hemkop.se", "pause": 10, "hours": None},
    "citygross": {"name": "City Gross", "base": "https://www.citygross.se", "pause": 2, "hours": None},
    "lidl": {"name": "Lidl", "base": "https://www.lidl.se", "pause": 2, "hours": None, "min": 60},
}
LIDL_CATEGORIES = ["broed-bakverk/h10096086", "djupfryst-mat-djupfryst-mat/h10071049", "drycker/h10071022",
                   "faerdigraetter/h10071020", "fisk-skaldjur/h10071050", "flingor-sylt-honung-bredbara-palaegg/h10096153",
                   "foder-foer-saellskapsdjur/h10071025", "frukt-groensaker/h10071012", "godis-snacks/h10096205",
                   "haelsa-skoenhet/h10096275", "hushall/h10096287", "kaffe-te-och-kakao/h10071683", "koett-fagel/h10095752",
                   "mejeri-ost-aegg/h10095761", "oljor-saser-och-kryddor/h10096110", "skafferi/h10096095"]


def open_now(chain: str, now: datetime | None = None) -> bool:
    """Får vi läsa kedjans sajt just nu, enligt dess robots.txt?"""
    hours = CHAINS[chain]["hours"]
    if not hours:
        return True
    now = now or datetime.now(timezone.utc)
    return hours[0] <= (now.hour, now.minute) < hours[1]


def _day(value) -> str | None:
    if not value:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, STHLM).date().isoformat()
    return str(value)[:10]


def _num(s) -> float | None:
    if isinstance(s, (int, float)):
        return float(s)
    try:
        return float(str(s).replace("kr", "").replace("\xa0", "").replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def _apply(p: dict, price, member: bool, until, cond) -> None:
    """Lägg på ett kampanjpris om det är lägre än det ordinarie och än tidigare kampanjer."""
    field = "mem" if member else "off"
    if price is None or price <= 0 or price >= p["ord"] or (p[field] is not None and price >= p[field]):
        return
    p.update({field: round(price, 2), "until": until, "cond": cond})


def parse_axfood(r: dict) -> dict | None:
    if not r.get("code") or not r.get("priceValue") or r.get("outOfStock"):
        return None
    cat = (r.get("googleAnalyticsCategory") or "").split("|")
    if any(c in SKIP for c in cat):
        return None
    kg = r.get("priceUnit") == "kr/kg"
    p = {"code": r["code"], "name": (r.get("name") or "").strip(), "line2": (r.get("productLine2") or "").replace("ca: ", "ca "),
         "cat": " ".join(cat[1:]).replace("-", " ").strip(), "kg": kg, "ord": round(float(r["priceValue"]), 2),
         "off": None, "mem": None, "until": None, "cond": None,
         "cmp": _num(r.get("comparePrice")), "cmpu": r.get("comparePriceUnit") or ""}
    for o in r.get("potentialPromotions") or []:
        v = o.get("price")
        v = v.get("value") if isinstance(v, dict) else v
        multi = (o.get("qualifyingCount") or 1) > 1
        label = (o.get("conditionLabel") or "").strip()
        if label.endswith("för") and o.get("rewardLabel"):  # "2 för" + "119,00"
            label = f"{label} {o['rewardLabel'].replace(',00', '')} kr"
        _apply(p, _num(v), o.get("campaignType") == "LOYALTY", _day(o.get("validUntil")),
               (label or f"vid köp av {o['qualifyingCount']}") if multi else None)
    return p


def parse_citygross(r: dict) -> dict | None:
    prices = ((r.get("productStoreDetails") or {}).get("prices")) or {}
    ordinary = prices.get("ordinaryPrice") or prices.get("currentPrice") or {}
    if not r.get("id") or not ordinary.get("price"):
        return None
    if any(str(r.get(k) or "").lower() in SKIP for k in ("superCategory", "category")):
        return None
    unit = {"KGM": "kg", "LTR": "l", "PCE": "st", "MTR": "m"}.get(ordinary.get("comparativePriceUnit") or "", "")
    p = {"code": r["id"], "name": (r.get("name") or "").strip(), "line2": (r.get("subtitle") or "").strip(),
         "cat": f"{r.get('category') or ''} {r.get('bfCategory') or ''}".lower().strip(), "kg": ordinary.get("unit") == "KGM",
         "ord": round(float(ordinary["price"]), 2), "off": None, "mem": None, "until": None, "cond": None,
         "cmp": ordinary.get("comparativePrice"), "cmpu": unit}
    for o in prices.get("promotions") or []:
        qty = o.get("minQuantity") or 1
        value = (o.get("priceDetails") or {}).get("price")
        if o.get("minAmount"):  # "handla för 500 kr"-kuponger gäller inte varan för sig
            continue
        total = o.get("value")
        cond = f"{qty} för {total:g} kr" if qty > 1 and isinstance(total, (int, float)) else (f"vid köp av {qty}" if qty > 1 else None)
        _apply(p, _num(value), bool(o.get("membersOnly")), _day(o.get("to")), cond)
    return p


def _lidl_day(ts) -> date | None:
    return datetime.fromtimestamp(ts, STHLM).date() if ts else None


def parse_lidl(r: dict, today: date | None = None) -> dict | None:
    """En vara ur Lidls erbjudandesidor. Priserna är desamma i hela landet.

    'från' i villkoret betyder att erbjudandet börjar senare i veckan. Saknas ordinarie pris är ord None."""
    today = today or date.today()
    per = next(iter((r.get("regionsPrices") or {}).values()), {})
    if not r.get("productId") or len(r.get("regions") or []) < 7:
        return None
    keyfacts = r.get("keyfacts") or {}
    p = {"code": f"lidl-{r['productId']}", "name": (r.get("title") or "").strip(), "line2": "", "cat": "", "kg": False, "ord": None,
         "off": None, "mem": None, "until": None, "cond": None, "cmp": None, "cmpu": ""}
    path = (keyfacts.get("wonCategoryPrimary") or "").split("/")
    p["cat"] = " ".join(path[2:]).lower()
    if any(w in p["cat"] for w in ("vin, öl", "tobak")):
        return None
    for field, offer in (("off", per.get("currentPrice")), ("mem", (per.get("currentLidlPlusPrice") or {}).get("price"))):
        if not offer or not offer.get("price"):
            continue
        end = _lidl_day(r.get("storeEndDate")) or date.fromisoformat(_day(offer.get("endDate")) or "2000-01-01")
        start = _lidl_day(r.get("storeStartDate"))
        if end < today:
            continue
        discount = offer.get("discount") or {}
        qty = int(m.group(1)) if (m := re.match(r"(\d+) för", discount.get("discountText") or "")) else 1
        price, old = offer["price"] / qty, (offer.get("oldPrice") or discount.get("deletedPrice") or 0) / qty
        unit, pack = (offer.get("basePrice") or {}).get("text") or "", (offer.get("packaging") or {}).get("text") or ""
        p["kg"] = unit.startswith("/kg")
        if p["kg"]:
            pack = unit[3:].strip(" ()").replace("Ca", "ca")
        elif m := re.match(r"([\d ]+,\d\d) kr/(kg|l|st)$", unit.replace("\xa0", " ")):
            p["cmp"], p["cmpu"] = round(_num(m.group(1)) * (old / price if old > price else 1), 2), m.group(2)
        brand = ((r.get("brand") or {}).get("name") or "").strip()
        p["line2"] = ", ".join(x for x in (string.capwords(brand) if brand.isupper() else brand, pack) if x)
        p["ord"] = round(old, 2) if old > price else p["ord"]
        text = html.unescape(re.sub(r"<[^>]+>", "\n", html.unescape(keyfacts.get("description") or ""))).replace("\xa0", " ")
        extra = re.search(r"Gäller vid köp[^\n]*", text)
        cond = [f"{qty} för {offer['price']:g} kr".replace(".", ",")] if qty > 1 else []
        cond += [extra.group(0).strip()] if extra else []
        cond += [f"från {start.day}/{start.month}"] if start and start > today else []
        if (end - today).days > 90 and field == "off" and not cond and old <= price:  # inget slutdatum: vanligt pris
            p["ord"] = round(price, 2)
            return p
        p.update({field: round(price, 2), "until": end.isoformat(), "cond": ", ".join(cond) or None,
                  "from": start.isoformat() if start else None})
    return p if p["off"] is not None or p["mem"] is not None else None


def lidl_rows(page: str) -> list[dict]:
    return [json.loads(html.unescape(m)) for m in re.findall(r'data-grid-data="([^"]+)"', page)]


def _fetch(chain: str, log) -> list[dict]:
    c, out, n = CHAINS[chain], {}, 0
    s = requests.Session()
    s.headers.update(HEADERS)
    if chain == "lidl":
        s.headers["Accept"] = "text/html"
    for cat in categories(chain):
        page, pages = 0, 1
        while page < pages:
            if not open_now(chain):
                raise RuntimeError("utanför sajtens besökstider")
            if n:
                time.sleep(c["pause"])
            n += 1
            if chain == "lidl":
                r = s.get(f"{c['base']}/h/{cat}", timeout=40)
                if r.status_code == 404:
                    break
                r.raise_for_status()
                r.encoding = "utf-8"
                pages, rows, parse = 1, lidl_rows(r.text), parse_lidl
            elif chain == "citygross":
                url = f"{c['base']}/api/v1/Loop54/category/{cat}/products"
                r = s.get(url, params={"skip": page * PAGE, "take": PAGE}, timeout=40)
                r.raise_for_status()
                d = r.json()
                pages, rows, parse = d.get("totalPages") or 1, d.get("items") or [], parse_citygross
            else:
                r = s.get(f"{c['base']}/c/{cat}", params={"page": page, "size": PAGE}, timeout=40)
                if r.status_code == 404 and page == 0:
                    log(f"  Sök: {c['name']} har ingen avdelning '{cat}' (bytt namn?). Hoppar över den.")
                    break
                r.raise_for_status()
                d = r.json()
                pages, rows, parse = (d.get("pagination") or {}).get("numberOfPages") or 1, d.get("results") or [], parse_axfood
            for row in rows:
                p = parse(row)
                if p:
                    out.setdefault(p["code"], p)
            page += 1
    log(f"  Sök: {c['name']} {len(out)} varor ({n} sidor)")
    if len(out) < c.get("min", 500):
        raise RuntimeError(f"orimligt få varor ({len(out)})")
    return list(out.values())


def fetch_all(chains: list[str], log=print) -> dict[str, list[dict]]:
    """{kedja: varor}. Kedjorna läses samtidigt, men varje sajt får bara ett anrop i taget."""
    def one(chain):
        if not open_now(chain):
            log(f"  Sök: {CHAINS[chain]['name']} läses bara 04:00–08:45 UTC, hoppar över nu.")
            return chain, None
        try:
            return chain, _fetch(chain, log)
        except (requests.RequestException, RuntimeError, ValueError, KeyError) as e:
            log(f"  Sök: {CHAINS[chain]['name']} kunde inte läsas ({e}).")
            return chain, None
    with ThreadPoolExecutor(max_workers=max(1, len(chains))) as ex:
        return {c: v for c, v in ex.map(one, chains) if v}


def fetch_stores(chain: str) -> list[list]:
    """[[namn, lat, lon, ort], …] från kedjans egen butikslista."""
    c = CHAINS[chain]
    if chain == "citygross":
        out = []
        for x in requests.get(c["base"] + "/api/v1/PageData/stores", headers=HEADERS, timeout=40).json():
            d = x["data"]
            lat, lon = (float(v) for v in d["storeLocation"]["coordinates"].split(","))
            out.append([f"City Gross {d['storeName'].strip()}", round(lat, 4), round(lon, 4), d["address"]["city"].strip()])
        return out
    rows = requests.get(c["base"] + "/axfood/rest/store", params={"online": "false"}, headers=HEADERS, timeout=40).json()
    return [[s["name"].strip(), round(s["geoPoint"]["latitude"], 4), round(s["geoPoint"]["longitude"], 4),
             (s["address"].get("town") or "").strip().title()]
            for s in rows if (s.get("geoPoint") or {}).get("latitude")]


def fetch_lidl_stores(known: dict, log=print) -> dict:
    """{adress på lidl.se: [namn, lat, lon, ort]}. Bara nya butikers sidor läses."""
    s = requests.Session()
    s.headers.update({**HEADERS, "Accept": "text/html"})
    r = s.get(CHAINS["lidl"]["base"] + "/s/sv-SE/butiker/sitemap.xml", timeout=40)
    r.raise_for_status()
    out = {}
    for path in re.findall(r"<loc>https://www\.lidl\.se(/s/sv-SE/butiker/[^/<]+/[^/<]+/)</loc>", r.text):
        if path in known:
            out[path] = known[path]
            continue
        time.sleep(CHAINS["lidl"]["pause"])
        page = s.get(CHAINS["lidl"]["base"] + path, timeout=40)
        if not page.ok:
            continue
        page.encoding = "utf-8"  # sidan säger inte själv vilken teckenkodning den har
        geo = re.search(r'"latitude":([\d.]+),"longitude":([\d.]+)', page.text)
        town, street = (re.search(rf'"{k}":"([^"]+)"', page.text) for k in ("addressLocality", "streetAddress"))
        if geo and town and street:
            t, g = (html.unescape(x.group(1)).strip() for x in (town, street))
            t = t.title() if t.isupper() else t
            out[path] = [f"Lidl {t} {re.sub(r' *\d.*$', '', g)}".strip(), round(float(geo.group(1)), 4), round(float(geo.group(2)), 4), t]
    return out


def update_stores(path: str, chains: list[str], log=print) -> dict:
    """Uppdaterar data/butiker.json. En kedja som inte svarar behåller sin senaste lista."""
    data = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    for chain in chains:
        if not open_now(chain):
            continue
        try:
            if chain == "lidl":
                pages = fetch_lidl_stores((data.get("lidl") or {}).get("pages") or {}, log)
                if len(pages) >= 100:
                    data[chain] = {"source": CHAINS[chain]["base"], "stores": sorted(pages.values()), "pages": pages}
                continue
            rows = fetch_stores(chain)
            if len(rows) >= 10:
                data[chain] = {"source": CHAINS[chain]["base"], "stores": sorted(rows)}
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            log(f"  Butikslista {chain}: {e}. Behåller den gamla.")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    return data


ICA_PAUSE = 5
ICA_SMALL = ("supermarket", "nara")


def fetch_ica(folder: str, formats: list[str], log=print) -> list[list]:
    """Veckans erbjudanden för varje ICA-butik, en fil per butik. Returnerar [[id, namn, lat, lon, ort, liten butik], …].

    Svarar ICA inte behålls förra filen; appen döljer själv erbjudanden som gått ut."""
    from .stores.ica import ica_row, parse_offers  # här för att undvika cirkelimport
    os.makedirs(folder, exist_ok=True)
    s = requests.Session()
    s.headers.update(HEADERS)
    s.headers["Accept"] = "text/html"
    stores, fails = {}, 0
    try:
        r = s.get("https://www.ica.se/butiker/sitemap.xml", timeout=60)
        r.raise_for_status()
        for fmt, slug, sid in re.findall(r"https://www\.ica\.se/butiker/([^/<]+)/[^/<]+/([^/<]+-(\d{7}))/", r.text):
            if fmt in formats:
                stores[sid] = (formats.index(fmt), fmt, slug)
    except requests.RequestException as e:
        log(f"  Sök: ICA:s butikslista kunde inte läsas ({e}).")
    for sid, (_, fmt, slug) in sorted(stores.items(), key=lambda x: x[1]):  # de stora butikerna först
        own = os.path.join(folder, f"{sid}.json")
        if os.path.exists(own) and date.fromtimestamp(os.path.getmtime(own)) == date.today():
            continue  # redan läst i dag
        time.sleep(ICA_PAUSE)
        try:
            r = s.get(f"https://www.ica.se/erbjudanden/{slug}/", timeout=40)
            if r.status_code == 404:
                continue
            r.raise_for_status()
            name = re.search(r'"profile":"[^"]*","name":"([^"]+)"', r.text)
            pos = re.search(r'"visitingCity":"([^"]*)","latitude":"([\d.]+)","longitude":"([\d.]+)"', r.text)
            offers = [ica_row(o) for o in parse_offers(r.text) if not restricted(o["name"], o["brand"], o["pack"])]
            if name and pos and offers:
                with open(os.path.join(folder, f"{sid}.json"), "w", encoding="utf-8") as f:
                    json.dump({"n": name.group(1), "lat": round(float(pos.group(2)), 4), "lon": round(float(pos.group(3)), 4),
                               "t": pos.group(1), "f": fmt, "v": offers}, f, ensure_ascii=False, separators=(",", ":"))
            fails = 0
        except requests.RequestException as e:
            fails += 1
            if fails >= 5:  # nekad eller nere: sluta fråga
                log(f"  Sök: ICA svarar inte ({e}), slutar försöka.")
                break
    out, today = [], date.today().isoformat()
    for fn in sorted(os.listdir(folder)):
        with open(os.path.join(folder, fn), encoding="utf-8") as f:
            d = json.load(f)
        if any(not v[6] or v[6] >= today for v in d["v"]):
            out.append([fn[:-5], d["n"], d["lat"], d["lon"], d["t"], int(d.get("f") in ICA_SMALL)])
    log(f"  Sök: ICA {len(out)} butiker med erbjudanden")
    return out


def build_search(raw: dict[str, list[dict]], fetched: str, members: dict[str, str], ica: list | None = None) -> dict:
    """Slår ihop kedjornas varor till filen som fliken Sök läser.

    v = [namn, detalj, kategori-index, säljs per kg, [[kedja, ord, erbj, medlem, t.o.m., villkor, jämförpris, enhet], …]]
    """
    chains = [c for c in CHAINS if raw.get(c)]
    cats: dict[str, int] = {}
    rows: dict[str, list] = {}
    for ci, chain in enumerate(chains):
        for p in raw[chain]:
            if restricted(p["name"], p["line2"], p["cat"]):
                continue
            row = rows.get(p["code"])
            if row is None:
                row = rows[p["code"]] = [p["name"], p["line2"], cats.setdefault(p["cat"], len(cats)), int(p["kg"]), []]
            if row[3] == int(p["kg"]):
                row[4].append([ci, p["ord"], p["off"], p["mem"], p["until"], p["cond"], p["cmp"], p["cmpu"]])
    return {"date": fetched, "chains": [{"id": c, "name": CHAINS[c]["name"], "program": members.get(c, "")} for c in chains],
            "cats": list(cats), "v": list(rows.values()), "ica": ica or []}
