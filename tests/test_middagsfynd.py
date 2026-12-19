"""Testar tolkningen av butikernas data och att hela bygget fungerar offline.

Exempeldata nedan har samma form som Willys sök-API och ICA:s erbjudandesidor
gav den 19 december 2026.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from middagsfynd.__main__ import main, next_monday  # noqa: E402
from middagsfynd.planner import plan_week  # noqa: E402
from middagsfynd.models import Price  # noqa: E402
from middagsfynd.render import info_lines  # noqa: E402
from middagsfynd.stores.ica import IcaAdapter, match_offer, parse_offers  # noqa: E402
from middagsfynd.stores.willys import price_product  # noqa: E402
from middagsfynd.models import StoreRef  # noqa: E402
from datetime import date  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

WILLYS_FLASKFARS = {"code": "101827096_ST", "name": "Fläskfärs", "productLine2": "GARANT, 800g",
                    "priceValue": 59.9, "priceUnit": "kr/st", "outOfStock": False,
                    "potentialPromotions": [{"campaignType": "LOYALTY", "qualifyingCount": 1,
                                             "price": {"value": 39.9}, "conditionLabel": "Spara 20,00 kr/st",
                                             "validUntil": 1797807599000}]}
WILLYS_KALROT = {"name": "Kålrot Hel Sverige Klass 1", "productLine2": "ca: 738g", "priceValue": 24.9,
                 "priceUnit": "kr/kg", "potentialPromotions": [{"campaignType": "GENERAL", "qualifyingCount": None,
                                                               "price": {"value": 7.9}, "validUntil": 1797807599000}]}
WILLYS_SALLADSLOK = {"name": "Salladslök Knippe", "productLine2": "100g", "priceValue": 14.9, "priceUnit": "kr/st",
                     "potentialPromotions": [{"campaignType": "GENERAL", "qualifyingCount": 2, "price": 7.5,
                                              "conditionLabel": "2 för", "validUntil": 1797807599000}]}


def ica_offer(id_, name, brand, pack, info, pm, regular, traits=(), valid="2026-12-27T00:00:00"):
    return {"id": id_, "details": {"brand": brand, "packageInformation": pack, "name": name, "mechanicInfo": info},
            "validTo": valid, "parsedMechanics": pm, "stores": [{"regularPrice": regular}], "traits": list(traits)}


ICA_OFFERS = [
    ica_offer("1", "Bregott", "Arla", "500 g", "2 för 70 kr",
              {"type": "Standard", "benefitType": "FIXED", "quantity": 2, "value2": "70", "value3": "", "value4": ""},
              "48,90-53,50", ["Stammis"]),
    ica_offer("2", "Fläskfärs", "ICA. Ursprung Sverige", "1 kg", "49,90 kr/st",
              {"type": "Standard", "benefitType": "FIXED", "quantity": 1, "value2": "49", "value3": "90", "value4": "/st"},
              "65,90"),
    ica_offer("3", "Brysselkål", "Sverige", "", "15 kr/kg",
              {"type": "Standard", "benefitType": "FIXED", "quantity": 0, "value2": "15", "value3": "", "value4": "/kg"},
              "45,80"),
    ica_offer("4", "Kycklingfärs", "Kronfågel", "800 g", "62,90 kr/st",
              {"type": "Standard", "benefitType": "FIXED", "quantity": 1, "value2": "62", "value3": "90", "value4": "/st"},
              "79,30"),
    ica_offer("5", "Strumpor", "", "", "20% rabatt",
              {"type": "Standard", "benefitType": "PERCOFF", "quantity": 0, "value2": "20", "value3": "", "value4": "rabatt"},
              "100"),
    ica_offer("6", "Leksaker", "", "", "Köp 4 betala för 3",
              {"type": "MultiLine", "benefitType": "BENFIXED", "quantity": 4, "value2": "betala", "value3": "för 3"}, "50"),
]


def ica_html(offers):
    body = ",".join(json.dumps(o, ensure_ascii=False).replace(":null", ":undefined") for o in offers)
    return f'<html><script>window.__INITIAL_DATA__ = {{"x":new Map([]),"offers":[{body}]}};</script></html>'


def test_willys_member_price():
    p = price_product(WILLYS_FLASKFARS, 1, None)
    assert (p.ord, p.mem, p.off, p.until) == (59.9, 39.9, None, "2026-12-20")


def test_willys_kilo_price():
    p = price_product(WILLYS_KALROT, 1, 0.7)
    assert p.ord == round(24.9 * 0.7, 2) and p.off == round(7.9 * 0.7, 2)


def test_willys_multibuy_keeps_condition():
    p = price_product(WILLYS_SALLADSLOK, 1, None)
    assert p.off == 7.5 and p.cond == "2 för"


def test_ica_parse():
    offers = {o["name"]: o for o in parse_offers(ica_html(ICA_OFFERS))}
    assert offers["Bregott"]["unit_price"] == 35 and offers["Bregott"]["stammis"]
    assert offers["Fläskfärs"]["unit_price"] == 49.9 and offers["Fläskfärs"]["regular"] == 65.9
    assert offers["Brysselkål"]["per_kg"]
    assert offers["Strumpor"]["unit_price"] == 80
    assert "Leksaker" not in offers  # "köp 4 betala för 3" stöds inte än


def test_ica_match_respects_exclude_and_kg():
    offers = parse_offers(ica_html(ICA_OFFERS))
    m = match_offer(offers, [{"words": ["fläskfärs"], "count": 1, "kg": None}], ["kycklingfärs"])
    assert m["price"] == 49.9
    b = match_offer(offers, [{"words": ["brysselkål"], "count": 1, "kg": 0.5}], [])
    assert b["price"] == 7.5
    assert match_offer(offers, [{"words": ["färs"], "count": 1, "kg": None}], ["kycklingfärs", "fläskfärs"]) is None


def test_ica_adapter_overlays_offers_on_base_prices():
    store = StoreRef(id="ica-test", adapter="ica", name="Maxi", label="Test", params={"slug": "x"})
    ad = IcaAdapter(store, os.path.join(ROOT, "data"), log=lambda *a: None)
    base = {"flask": Price("Fläskfärs 1 kg, ICA", 65.9), "lok": Price("Gul lök 1 kg, ICA", 9.9)}
    out = ad.prices(["flask", "lok"], base, html=ica_html(ICA_OFFERS))
    assert out["flask"].off == 49.9 and out["flask"].source == "erbjudande"
    assert out["lok"].ord == 9.9 and out["lok"].source == "baspris"


def test_info_only_claims_fresh_offers_when_fetched():
    ica = [StoreRef(id=i, adapter="ica", name="Maxi", label=i, chain="ica") for i in ("a", "b")]
    wil = StoreRef(id="w", adapter="willys", name="Willys", chain="willys")
    base, offer = Price("x", 10, source="baspris"), Price("x", 10, off=5, source="erbjudande")
    info = lambda prices: " ".join(info_lines(ica + [wil], prices, date(2026, 12, 21), date(2026, 12, 21)))  # noqa: E731
    live = {"w": {"x": Price("x", 10)}}
    ok = info({"a": {"x": offer, "y": base}, "b": {"x": offer, "y": base}, **live})
    assert "ICA-erbjudanden är uppdaterade" in ok and "Willys priser" not in ok
    blocked = info({"a": {"x": base}, "b": {"x": base}, **live})
    assert "uppdaterade" not in blocked and "ICA-erbjudanden är inte med" in blocked
    partly = info({"a": {"x": offer, "y": base}, "b": {"x": base}, **live})
    assert "uppdaterade" not in partly and "inte med för Maxi b" in partly
    assert "Willys priser är senast kända" in info({"a": {"x": base}, "b": {"x": base}, "w": {"x": base}})


def test_next_monday():
    assert next_monday(date(2026, 12, 19)) == date(2026, 12, 21)  # lördag -> nästa måndag
    assert next_monday(date(2026, 12, 23)) == date(2026, 12, 21)  # onsdag -> samma vecka


def test_planner_variety():
    recipes = json.load(open(os.path.join(ROOT, "data", "recipes.json"), encoding="utf-8"))
    snap = json.load(open(os.path.join(ROOT, "data", "snapshot.json"), encoding="utf-8"))
    prices = {s: {k: Price(**v) for k, v in per.items()} for s, per in snap.items()}
    plan, _ = plan_week(recipes, prices, {"planner": {"max_per_protein": 2}}, log=lambda *a: None)
    assert len(plan) == 7 and len(set(plan)) == 7
    prot = [recipes[k]["protein"] for k in plan]
    assert max(prot.count(p) for p in prot) <= 2


def test_offline_build(tmp_path):
    path = main(["--offline", "--monday", "2026-12-21", "--out", str(tmp_path), "--quiet"])
    html = open(path, encoding="utf-8").read()
    assert "const STORES=" in html and "Vecka 52" in html and "/*DATA*/" not in html
    assert "__LOGO_URI__" not in html
