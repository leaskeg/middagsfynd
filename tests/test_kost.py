"""Testar kostvalen: att inget otillåtet slinker igenom, varken i varorna eller i texten.

Själva bytena görs i appen (JavaScript i web/template.html), så testet kör den koden i Node.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name):
    with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
        return json.load(f)


ITEMS, RECIPES, KOST, RULES, SNAP = (load(f) for f in ("items.json", "recipes.json", "kost.json", "willys_products.json", "snapshot.json"))
IMPLIED = {"allt": [], "pesc": ["kott"], "vego": ["kott", "fisk"], "vegan": ["kott", "fisk", "mjolk", "agg", "djur"]}
# ord som inte får stå kvar i ingredienserna
FORBIDDEN = {
    "kott": r"nötfärs|fläsk|kyckling|bacon|korv|skinka|köttbuljong|lövbiff|grytbitar|chorizo|kassler|lamm",
    "fisk": r"\blax|torsk|\bsej|\bsill|tonfisk|ansjovis|rödspätta|fiskpinn",
    "mjolk": r"(?<!kokos)mjölk(?!fri)|yoghurt|crème|vispgrädde|(?<!jordnöts)smör|fetaost|mozzarella|västerbotten|grana|halloumi|vitlökssås|laktosfri",
    "gluten": r"(?<!glutenfri )(?<!glutenfria )(vetemjöl|fusilli|makaroner|spaghetti|lasagneplattor|hamburgerbröd|pitabröd|tortillabröd|baguetter|panko)"
              r"|sojasås|äggnudlar|bulgur|couscous|rågmjöl|pizzadeg|gnocchi|(?<!glutenfritt )ströbröd",
    "agg": r"\bägg|äggnudlar|(?<!vegansk )majonnäs",
    "notter": r"jordnöt|cashew|nötter|pesto",
    "djur": r"honung",
    "soja": r"soja|tofu|vegofärs",
    "flask": r"fläsk|bacon|prinskorv|falukorv|skinka|kassler",
    "not": r"nötfärs|grytbitar av nöt|lövbiff|högrev",
    "laktos": r"(?<!laktosfri )(vispgrädde|crème fraiche|turkisk yoghurt|fetaost|halloumi|mozzarella)|(?<!kokos)(?<!laktosfri )mjölk(?!fri)",
}
CASES = [(d, u) for d in IMPLIED for u in ([], ["laktos"], ["gluten"], ["mjolk"], ["agg"], ["notter"], ["soja"], ["fisk"], ["flask", "not"],
                                             ["gluten", "laktos"], ["mjolk", "gluten", "agg"])]


def node(script):
    if not shutil.which("node"):
        pytest.skip("Node saknas")
    html = open(os.path.join(ROOT, "web", "template.html"), encoding="utf-8").read()
    code = html.split("/*KOST-BÖRJAN*/")[1].split("/*KOST-SLUT*/")[0]
    return json.loads(subprocess.run(["node", "-"], input=f"{code};console.log(JSON.stringify({script}))",
                                     capture_output=True, encoding="utf-8", check=True).stdout)


@pytest.fixture(scope="module")
def built():
    raw = {k: {"t": r["title"], "m": r["minutes"], "tag": r["tag"], "need": r["need"], "ing": r["ingredients"], "st": r["steps"],
               "tip": r["tip"], "p": r["protein"]} for k, r in RECIPES.items()}
    out = node(f"((raw,items,kost,cases)=>cases.map(([diet,undvik])=>bygg(raw,items,kost,{{diet,undvik,fisk:0,veg:0,rott:7}}).r))"
               f"({json.dumps(raw)},{json.dumps(ITEMS)},{json.dumps(KOST)},{json.dumps(CASES)})")
    return {(d, *u): r for (d, u), r in zip(CASES, out)}


def test_enough_recipes():
    assert len(RECIPES) >= 218 + 304
    assert len({r["title"].lower() for r in RECIPES.values()}) == len(RECIPES)


def test_every_item_can_be_priced_and_is_classified():
    for k in {i for r in RECIPES.values() for i in r["need"]} | {b for m in KOST["byt"].values() for b, _ in m.values()}:
        assert k in ITEMS and k in RULES, k
        assert any(k in per for per in SNAP.values()), k
    assert set(KOST["har"]) | set(KOST["kolla"]) <= set(ITEMS)


def test_vegetarian_recipes_have_no_meat_or_fish():
    for k, r in RECIPES.items():
        tags = {t for i in r["need"] for t in KOST["har"].get(i, [])}
        assert (r["protein"] == "veg") == (not tags & {"kott", "fisk"}), k


def test_nothing_forbidden_is_left(built):
    for (diet, *avoid), recipes in built.items():
        out = set(IMPLIED[diet]) | set(avoid)
        for k, r in recipes.items():
            for i in r["need"]:
                assert not out & set(KOST["har"].get(i, [])), (diet, avoid, k, i)
            for tag in out:
                for line in r["ing"]:
                    assert not re.search(FORBIDDEN[tag], line, re.I), (diet, avoid, k, line)


def test_enough_to_choose_from(built):
    n = {c: len(r) for c, r in built.items()}
    assert n[("vegan",)] >= 35 and n[("vego", "laktos")] >= 50 and n[("allt", "gluten", "laktos")] >= 150
    assert n[("vegan", "mjolk", "gluten", "agg")] >= 21 and min(n.values()) >= 14, n


def test_default_diet_leaves_the_text_alone(built):
    for k, r in built[("allt", "laktos")].items():
        assert r["ing"] == RECIPES[k]["ingredients"] and r["st"] == RECIPES[k]["steps"] and r["need"] == RECIPES[k]["need"]
    assert len(built[("allt", "laktos")]) == len(RECIPES)


PORTIONS = [  # text, portioner, är det en ingrediens?, väntat
    ("300 g pasta", 4, True, "400 g pasta"), ("2 ½ dl havregrädde", 6, True, "5 dl havregrädde"),
    ("1 gul lök", 6, True, "2 gula lökar"), ("2 vitlöksklyftor", 2, True, "1 ½ vitlöksklyfta"), ("3 hamburgerbröd", 5, True, "5 hamburgerbröd"),
    ("1 ägg", 4, True, "1 ägg"), ("2 ägg och 2 äggulor", 2, True, "1 ägg och 1 äggula"), ("1 msk soja", 1, True, "1 tsk soja"),
    ("3 högrevsburgare à 150 g", 4, True, "4 högrevsburgare à 150 g"), ("2–3 msk röd currypasta", 6, True, "4–6 msk röd currypasta"),
    ("2 tsk ättika (12 %)", 6, True, "4 tsk ättika (12 %)"), ("Senap", 6, True, "Senap"), ("1 paket glutenfria baguetter", 6, True, "2 paket glutenfria baguetter"),
    ("Sätt ugnen på 200 °C. Baka i 15–20 min.", 6, False, "Sätt ugnen på 200 °C. Baka i 15–20 min."),
    ("Häll på 8 dl vatten och sjud i 10 min.", 6, False, "Häll på 16 dl vatten och sjud i 10 min."),
    ("Forma 6 biffar och stek 4 min per sida.", 4, False, "Forma 8 biffar och stek 4 min per sida."),
    ("Är paketet på 800 g fryser du in den halva du inte använder.", 6, False, "Är paketet på 800 g fryser du in den halva du inte använder."),
    ("Stek i 1 cm olja tills filén är 65 °C.", 6, False, "Stek i 1 cm olja tills filén är 65 °C."),
    ("Krama den med saften av 1 lime och ½ tsk salt.", 6, False, "Krama den med saften av 2 limefrukter och 1 tsk salt."),
]


def test_portions_rescale_amounts_but_not_times_or_temperatures():
    got = node(f"{json.dumps([p[:3] for p in PORTIONS])}.map(([s,p,i])=>skala(s,p/3,i))")
    assert got == [p[3] for p in PORTIONS]


def test_portions_keep_every_time_and_temperature():
    steps = [s for r in RECIPES.values() for s in r["steps"]]
    fixed = re.compile(r"[\d–½¼¾ ]+(?:min|°C|timm|sek|cm)")
    for n in (1, 2, 4, 5, 8, 12):
        for a, b in zip(steps, node(f"{json.dumps(steps)}.map(s=>skala(s,{n}/3))")):
            assert fixed.findall(a) == fixed.findall(b), (n, a, b)
            assert "\u0001" not in b and "NaN" not in b and "undefined" not in b


def test_portions_scale_the_shopping_list():
    raw = {"x": {"t": "", "m": 1, "tag": "", "need": {"kyck": 0.3, "ris": 0.5}, "ing": [], "st": [], "tip": "", "p": "kyckling"}}
    out = node(f"bygg({json.dumps(raw)},{json.dumps(ITEMS)},{json.dumps(KOST)},{{diet:'allt',undvik:['laktos'],rott:7,port:6}}).a.x.need")
    assert out == {"kyck": pytest.approx(0.6), "ris": pytest.approx(1)}
