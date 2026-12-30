"""Hela sortimentet från ICA Maxi Moraberg (handlaprivatkund.ica.se), till fliken Sök.

Kör på en egen dator: pip install websocket-client && python -m middagsfynd.ica_sortiment
(skriver data/ica_sortiment.json)

ICA:s e-handel släpper inte in skript eller dolda webbläsare. ICA Support har enligt ägaren godkänt
automatisk avläsning (december 2026), så länge den inte påverkar webbplatsen. Därför: ett synligt
Chrome-fönster, ett anrop i taget med paus emellan. Visar ICA frågan ”är du människa?” väntar skriptet
på att en människa svarar. Det löser den aldrig själv, och kan därför inte köras på GitHub.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import date, timedelta

from .catalog import restricted

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "ica_sortiment.json")
STORE = "1003735"
BASE = f"https://handlaprivatkund.ica.se/stores/{STORE}"
PAUSE = 3
BATCH = 100  # varor per anrop
CAP = 290  # en avdelningssida listar högst 300 rader (med dubbletter), så resten finns i underavdelningarna
SKIP = ("Apotek", "Tobak")  # läses aldrig, som för de andra kedjorna
MIN_ITEMS = 5000  # färre än så betyder att något gått fel, då behålls förra filen
HUMAN_WAIT = 15 * 60

# körs i sidan: avdelningens varunummer och, för startsidan, trädet med avdelningar
PAGE_JS = """(async()=>{const r=await fetch(%s);if(!r.ok)return JSON.stringify({status:r.status});
const t=await r.text(),i=t.indexOf('__INITIAL_STATE__'),j=t.indexOf('{',i),e=t.indexOf('</script>',j);
if(i<0)return JSON.stringify({status:'ingen data'});
const d=JSON.parse(t.slice(j,e).trim().replace(/;$/,'').replace(/:\\s*undefined/g,':null')).data;
const c=d.products.catalogue.data||{},g=c.productGroups||[];
return JSON.stringify({status:200,ids:[...new Set(g.flatMap(x=>x.products))],raw:g.reduce((n,x)=>n+x.products.length,0),
total:c.currentCategory?.productCount||0,sub:(c.categories||[]).map(x=>[x.id,x.fullURLPath,x.name])})})()"""

PRODUCTS_JS = """(async()=>{const r=await fetch('/stores/%s/api/webproductpagews/v6/products',{method:'PUT',
headers:{'content-type':'application/json','x-csrf-token':window.__INITIAL_STATE__.session.csrf.token},body:JSON.stringify(%s)});
if(!r.ok)return JSON.stringify({status:r.status});
return JSON.stringify({status:200,p:(await r.json()).products.map(p=>({id:p.productId,n:p.name,b:p.brand,s:p.packSizeDescription,
o:p.price?.amount,u:p.unitPrice,pp:p.promoPrice?.amount,pr:(p.promotions||[]).map(x=>x.description),a:p.available,al:p.alcohol,c:p.categoryPath}))})})()"""

UNITS = {"PER_1KG": "kg", "PER_1KG_WITHOUT_LIQUID": "kg", "PER_LITRE": "l", "PER_DRINKABLE_LITRE": "l",
         "EACH": "st", "PER_1M": "m", "PER_WASH": "tvätt"}


class Blocked(RuntimeError):
    pass


def find_chrome() -> str:
    for base in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        path = os.path.join(os.environ.get(base, ""), "Google", "Chrome", "Application", "chrome.exe")
        if os.path.exists(path):
            return path
    if path := shutil.which("google-chrome") or shutil.which("chromium"):
        return path
    raise SystemExit("Hittar inte Google Chrome.")


class Browser:
    """Ett vanligt Chrome-fönster med egen profil, styrt över Chromes felsökningsport (bara på den här datorn)."""

    def __init__(self, url: str):
        import websocket  # bara det här skriptet behöver paketet

        profile = os.path.join(ROOT, ".cache", "ica-chrome")
        port_file = os.path.join(profile, "DevToolsActivePort")
        if os.path.exists(port_file):
            os.remove(port_file)
        self.proc = subprocess.Popen([find_chrome(), "--remote-debugging-port=0", f"--user-data-dir={profile}",
                                      "--no-first-run", "--no-default-browser-check", url])
        for _ in range(60):
            time.sleep(0.5)
            try:
                with open(port_file, encoding="utf-8") as f:
                    port = int(f.readline())
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as r:
                    page = next(t for t in json.load(r) if t["type"] == "page" and "ica.se" in t["url"])
                break
            except (OSError, ValueError, StopIteration):
                continue
        else:
            self.proc.kill()
            raise Blocked("Chrome startade inte (är ett annat fönster för ICA redan öppet?)")
        self.ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=120, suppress_origin=True)
        self.n = 0

    def send(self, method: str, **params) -> dict:
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            d = json.loads(self.ws.recv())
            if d.get("id") == self.n:
                if "error" in d:
                    raise Blocked(d["error"].get("message", "fel i webbläsaren"))
                return d["result"]

    def js(self, script: str):
        """Kör i sidan och returnerar tolkat JSON-svar."""
        r = self.send("Runtime.evaluate", expression=script, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise Blocked(r["exceptionDetails"].get("exception", {}).get("description", "fel i sidan")[:300])
        return json.loads(r["result"]["value"])

    def close(self) -> None:
        try:
            self.send("Browser.close")  # stänger snällt, så att kakorna sparas till nästa vecka
            self.proc.wait(timeout=20)
        except Exception:  # fönstret kan redan vara stängt
            self.proc.kill()


def open_store(browser: Browser, log) -> dict:
    """Går till startsidan och väntar tills ICA släpper in. Returnerar trädet med avdelningar."""
    browser.send("Page.navigate", url=BASE + "/categories")
    deadline, told = time.time() + HUMAN_WAIT, False
    while True:
        time.sleep(5)
        try:
            state = browser.js("JSON.stringify({title:document.title,"
                               "tree:window.__INITIAL_STATE__?.data?.categories??null})")
        except Blocked:  # sidan laddas om just nu
            state = {}
        if (state.get("tree") or {}).get("root") and "human" not in state["title"].lower():
            return state["tree"]
        if not told:
            log("Väntar på ICA. Frågar sidan om du är människa, svara i Chrome-fönstret.")
            told = True
        if time.time() > deadline:
            raise Blocked("ingen svarade på ICA:s fråga")


def ask(browser: Browser, script: str, log) -> dict:
    """Ett anrop med paus före. Säger ICA nej öppnas sidan om en gång (och människan får svara), sedan ger vi upp."""
    for attempt in (1, 2):
        time.sleep(PAUSE)
        d = browser.js(script)
        if d.get("status") == 200:
            return d
        if attempt == 1:
            log(f"  ICA svarade {d.get('status')}, öppnar sidan igen.")
            open_store(browser, log)
    raise Blocked(f"ICA svarade {d.get('status')}")


def collect_ids(browser: Browser, tree: dict, log) -> list[str]:
    """Alla varunummer. En sida listar högst 300 rader; har avdelningen fler läses dess underavdelningar."""
    cats, found = tree["categories"], {}

    def walk(cid, path):
        page = ask(browser, PAGE_JS % json.dumps(f"/stores/{STORE}/categories/{path}/{cid}"), log)
        found.update(dict.fromkeys(page["ids"]))
        if page["raw"] < CAP and len(page["ids"]) >= page["total"]:
            return
        if not page["sub"]:
            log(f"  {path}: {page['total']} varor, bara {len(page['ids'])} listas.")
        for child, child_path, _ in page["sub"]:
            walk(child, child_path)

    for cid in tree["root"]:
        if cats[cid]["name"] not in SKIP:
            walk(cid, cats[cid]["fullURLPath"])
            log(f"  {cats[cid]['name']}: {len(found)} varor hittills")
    return list(found)


def parse(p: dict, until: str) -> list | None:
    """[namn, detalj, per kg, ordinarie, erbjudande, stammispris, t.o.m., villkor, jämförpris, enhet]

    Samma form som ICA:s veckoerbjudanden i catalog.py, med jämförpris sist. ICA anger inget slutdatum i
    e-handeln, så erbjudanden gäller veckan de lästes."""
    path = p.get("c") or []
    if not p.get("o") or not p.get("a") or p.get("al") or (path and path[0] in SKIP):
        return None
    if restricted(p["n"], p.get("b"), " ".join(path)):
        return None
    ordinary = float(p["o"])
    price, cond, member = None, None, False
    for text in p.get("pr") or []:
        text = text or ""
        multi = re.search(r"(\d+) för (\d+(?:[,.]\d+)?)", text)
        if p.get("pp") and float(p["pp"]) < ordinary:
            price = float(p["pp"])
        elif multi:
            price, cond = float(multi.group(2).replace(",", ".")) / int(multi.group(1)), multi.group(0) + " kr"
        else:
            continue
        member = "stammis" in text.lower()
        if not cond and (limit := re.search(r"Max [^,]+", text)):
            cond = limit.group(0).strip()
        break
    if price is not None and price >= ordinary:
        price = cond = None
    unit = p.get("u") or {}
    cmp = float(unit["price"]["amount"]) if unit.get("price") else None
    return [p["n"], ", ".join(x for x in (p.get("b"), p.get("s")) if x), 0, ordinary,
            None if member or price is None else round(price, 2), round(price, 2) if member and price else None,
            until if price is not None else None, cond, cmp, UNITS.get(unit.get("unitName"), "")]


def fetch(log=print) -> list[list]:
    browser = Browser(BASE + "/categories")
    try:
        ids = collect_ids(browser, open_store(browser, log), log)
        log(f"Hämtar priser för {len(ids)} varor…")
        until = (date.today() + timedelta(days=6 - date.today().weekday())).isoformat()
        rows = {}
        for i in range(0, len(ids), BATCH):
            for p in ask(browser, PRODUCTS_JS % (STORE, json.dumps(ids[i:i + BATCH])), log)["p"]:
                if row := parse(p, until):
                    rows[p["id"]] = row
        return sorted(rows.values())
    finally:
        browser.close()


def main() -> None:
    try:
        rows = fetch()
    except Exception as e:  # vad som än går fel behålls förra filen
        sys.exit(f"ICA-sortimentet kunde inte läsas ({e}). Förra filen behålls.")
    if len(rows) < MIN_ITEMS:
        sys.exit(f"Orimligt få varor ({len(rows)}). Förra filen behålls.")
    with open(OUT, "w", encoding="utf-8") as f:  # en vara per rad, så att veckans ändringar blir små i git
        f.write(f'{{"date":"{date.today().isoformat()}","store":"{STORE}","v":[\n')
        f.write(",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows))
        f.write("\n]}\n")
    print(f"Klar: {len(rows)} varor i {OUT}")


if __name__ == "__main__":
    main()
