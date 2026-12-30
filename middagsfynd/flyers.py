"""Reklamblad från eReklamblad, för kedjorna som inte läses direkt (Coop, Tempo, Matöppet m.fl.).

Läser eReklamblads öppna server för AI-assistenter (https://ereklamblad.se/mcp, ingen inloggning). eReklamblad
har enligt ägaren godkänt automatisk hämtning (december 2026). Ett anrop i taget med paus emellan.

Bladen är ofta egna för varje butik eller ort. Därför tas butikerna fram först (ett rutnät över Sverige), och
för en butik som ännu saknar blad frågas vilka blad som gäller just där. Varje blad läses sedan en gång.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime

import requests

from .catalog import STHLM, restricted
from .location import distance_km

URL = "https://ereklamblad.se/mcp"
PAUSE = 1
PAGE = 100
GRID_KM = 40  # avstånd mellan punkterna som butikerna söks från
# De här kedjorna läses redan från sina egna sajter. Matsmart har bara nätbutik.
SKIP = re.compile(r"^(ica|maxi ica|willys|hemköp|city ?gross|lidl|matsmart)\b", re.I)
# Flera bladnamn hör till samma kedja, med samma medlemskort.
CHAIN_NAMES = (("coop", "Coop"), ("stora coop", "Coop"))


def chain_of(name: str) -> tuple[str, str]:
    """('coop', 'Coop') för Coop, Coop X:-TRA och Stora Coop; annars ('tempo', 'Tempo') osv."""
    low = name.lower()
    name = next((chain for start, chain in CHAIN_NAMES if low.startswith(start)), name)
    return re.sub(r"[^a-z0-9]", "", name.lower().translate(str.maketrans("åäö", "aao"))), name


def shop_name(store: str, chain: str) -> str:
    """Vissa butiker heter bara som orten; då sätts kedjan före."""
    store = store.strip()
    return store if chain.lower() in store.lower() else f"{chain} {store}"


class Client:
    def __init__(self, pause: float = PAUSE):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": "Middagsfynd-bot/1.0 (+https://github.com/leaskeg/middagsfynd)",
                               "Accept": "application/json, text/event-stream"})
        self.pause, self.n, self.started = pause, 0, False

    def _post(self, method: str, params: dict, notify: bool = False):
        self.n += 1
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            body["id"] = self.n
        r = self.s.post(URL, json=body, timeout=60)
        r.raise_for_status()
        if "mcp-session-id" in r.headers:
            self.s.headers["mcp-session-id"] = r.headers["mcp-session-id"]
        if notify:
            return None
        r.encoding = "utf-8"
        text = r.text
        if text.lstrip().startswith(("event", "data")):
            text = [line[5:] for line in text.splitlines() if line.startswith("data:")][-1]
        d = json.loads(text)
        if "error" in d or d["result"].get("isError"):
            raise RuntimeError(f"{method}: {str(d.get('error') or d['result'].get('content'))[:200]}")
        return d["result"]

    def call(self, tool: str, **args) -> dict:
        if not self.started:
            self._post("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "Middagsfynd-bot", "version": "1.0"}})
            self._post("notifications/initialized", {}, notify=True)
            self.started = True
        for attempt in (1, 2, 3):
            time.sleep(self.pause * attempt)
            try:
                return self._post("tools/call", {"name": tool, "arguments": args})["structuredContent"]
            except (requests.RequestException, ValueError, RuntimeError, KeyError, IndexError):
                if attempt == 3:
                    raise


def grid(points: list, km: float = GRID_KM) -> list:
    out = []
    for p in points:
        if all(distance_km(p, q) > km for q in out):
            out.append(p)
    return out


def _day(value: str) -> str:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z").astimezone(STHLM).date().isoformat()


def pieces(detail: str, price: float) -> int:
    """Hur många förpackningar priset gäller, enligt jämförpriset: 450 g för 129 kr/kg men priset 699 kr = 12 st.

    Blad skriver inte alltid ut "2 för". Stämmer det inte nästan jämnt ut räknas priset för en förpackning."""
    size = re.search(r"(?:(\d+)\s?x\s?)?(?<![\d.,])(\d+(?:[.,]\d+)?)\s?(kg|g|liter|l|cl|ml)\b", detail)
    compare = re.search(r"(?:jfr|jmf)\D{0,12}(\d+(?:[.,:]\d+)?)[^/]{0,6}/\s?(?:kg|liter|l)\b", detail, re.I)
    if not size or not compare:
        return 1
    amount = int(size.group(1) or 1) * float(size.group(2).replace(",", "."))
    amount *= {"kg": 1, "g": .001, "liter": 1, "l": 1, "cl": .01, "ml": .001}[size.group(3)]
    one = amount * float(compare.group(1).replace(",", ".").replace(":", "."))
    if one <= 0 or price / one < 1.8:
        return 1
    count = round(price / one)
    return count if abs(price / one - count) <= count * .05 else 1


def parse(o: dict, today: str) -> list | None:
    """[namn, detalj, per kg, ordinarie, erbjudande, medlemspris, t.o.m., villkor, från], som för ICA och Lidl."""
    member = o.get("price") is None
    price = o.get("membershipPrice") if member else o.get("price")
    text = o.get("description") or ""
    if not price or not o.get("name") or o.get("source") != "publication" or restricted(o["name"], text):
        return None
    start, until = _day(o["validFrom"]), _day(o["validUntil"])
    if until < today:
        return None
    detail = " ".join(text.split())
    # "2 för 22:-": priset gäller alla tillsammans
    multi = re.search(r"\b(\d+) för (\d+(?:[.,]\d+)?)", detail)
    count = int(multi.group(1)) if multi and abs(float(multi.group(2).replace(",", ".")) - price) < .01 else 1
    by_weight = o.get("baseUnit") == "kilogram" and abs((o.get("unitPrice") or 0) - price) < .01
    if count == 1 and not by_weight:
        count = pieces(detail, price)
    cond = f"{count} för {price:g} kr".replace(".", ",") if count > 1 else None
    if not cond and (limit := re.search(r"Max \d+ [^.]*hushåll", detail)):
        cond = limit.group(0)
    # kilopris: jämförpriset är samma som priset, och det är ingen kiloförpackning
    pack = re.search(r"(?<![\d:,])(\d+(?:[.,]\d+)?)\s?(kg|g)\b", detail)
    one_kg = bool(pack) and float(pack.group(1).replace(",", ".")) * (1000 if pack.group(2) == "kg" else 1) == 1000
    per_kg = count == 1 and by_weight and not one_kg
    saved = o.get("savings") or 0
    each = round(price / count, 2)
    return [o["name"], detail, int(per_kg), round((price + saved) / count, 2) if saved > 0 else None,
            None if member else each, each if member else None, until, cond, start if start > today else None]


def fetch(folder: str, points: list, log=print, client: Client | None = None) -> list[list]:
    """Skriver ett blad per fil i folder och returnerar [[butiks-id, namn, lat, lon, ort, kedja, kedjans namn, blad], …]."""
    c = client or Client()
    today = date.today().isoformat()
    spots = grid(points)
    coords = lambda p: {"latitude": p[0], "longitude": p[1]}  # noqa: E731

    businesses = {}
    for p in spots:
        for cat in c.call("publications_list", coordinates=coords(p), limit=100)["categories"]:
            if cat["id"] == "groceries":
                businesses.update({b["id"]: b["name"] for b in cat["businesses"] if not SKIP.match(b["name"])})
    log(f"  Reklamblad: {', '.join(sorted(businesses.values()))}")

    stores = {}
    for bid in businesses:
        for p in spots:
            found = c.call("stores_search", coordinates=coords(p), businessIds=[bid], limit=100,
                           maxRadiusMeters=GRID_KM * 2000)["stores"]
            for s in found:
                stores.setdefault(s["id"], s)
    log(f"  Reklamblad: {len(stores)} butiker")

    os.makedirs(folder, exist_ok=True)
    of_store, seen = {}, {}  # butik -> blad, blad -> antal erbjudanden
    for sid, s in sorted(stores.items()):
        if sid in of_store:
            continue
        here = coords((s["coordinates"]["latitude"], s["coordinates"]["longitude"]))
        listed = c.call("publications_list", coordinates=here, limit=100)
        for b in (b for cat in listed["categories"] for b in cat["businesses"] if b["id"] == s["business"]["id"]):
            for pub in b["publications"]:
                pid = pub["id"]
                if pid not in seen:
                    seen[pid] = _read(c, folder, pid, b["name"], here, today)
                    if seen[pid]:
                        for other in c.call("stores_search", coordinates=here, publicationId=pid, limit=100,
                                            maxRadiusMeters=1_000_000)["stores"]:
                            if other["id"] in stores:
                                of_store.setdefault(other["id"], pid)
                if seen[pid]:
                    of_store.setdefault(sid, pid)

    index = []
    for sid, pid in of_store.items():
        s = stores[sid]
        key, name = chain_of(s["business"]["name"])
        index.append([sid, shop_name(s["name"], name), round(s["coordinates"]["latitude"], 4),
                      round(s["coordinates"]["longitude"], 4), (s.get("city") or "").strip(), key, name, pid])
    log(f"  Reklamblad: {len(index)} butiker med erbjudanden, {sum(map(bool, seen.values()))} blad")
    return sorted(index, key=lambda r: r[1])


def _read(c: Client, folder: str, pid: str, name: str, here: dict, today: str) -> int:
    rows, offset = [], 0
    while True:
        got = c.call("offers_search", coordinates=here, publicationIds=[pid], limit=PAGE, offset=offset)
        offers = got["queries"][0]["offers"]
        rows += [row for o in offers if (row := parse(o, today))]
        offset += PAGE
        if len(offers) < PAGE:
            break
    if rows:
        with open(os.path.join(folder, f"{pid}.json"), "w", encoding="utf-8") as f:
            json.dump({"n": name, "v": rows}, f, ensure_ascii=False, separators=(",", ":"))
    return len(rows)
