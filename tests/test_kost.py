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


@pytest.fixture(scope="module")
def built():
    if not shutil.which("node"):
        pytest.skip("Node saknas")
    html = open(os.path.join(ROOT, "web", "template.html"), encoding="utf-8").read()
    code = html.split("/*KOST-BÖRJAN*/")[1].split("/*KOST-SLUT*/")[0]
    raw = {k: {"t": r["title"], "m": r["minutes"], "tag": r["tag"], "need": r["need"], "ing": r["ingredients"], "st": r["steps"],
               "tip": r["tip"], "p": r["protein"]} for k, r in RECIPES.items()}
    js = (f"{code};const raw={json.dumps(raw)},items={json.dumps(ITEMS)},kost={json.dumps(KOST)},cases={json.dumps(CASES)};"
          "console.log(JSON.stringify(cases.map(([diet,undvik])=>bygg(raw,items,kost,{diet,undvik,fisk:0,veg:0,rott:7}).r)))")
    out = subprocess.run(["node", "-"], input=js, capture_output=True, encoding="utf-8", check=True).stdout
    return {(d, *u): r for (d, u), r in zip(CASES, json.loads(out))}


def test_enough_recipes():
    assert len(RECIPES) >= 184 + 34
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
