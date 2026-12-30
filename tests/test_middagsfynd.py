"""Testar tolkningen av butikernas data och att hela bygget fungerar offline.

Exempeldata nedan har samma form som Willys sök-API och ICA:s erbjudandesidor
gav den 19 december 2026.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from middagsfynd import catalog  # noqa: E402
from middagsfynd.__main__ import cached_catalogs, fetched_today, main, next_monday, write_ica  # noqa: E402
from middagsfynd.stores.katalog import match, share_names  # noqa: E402
from middagsfynd.planner import plan_week  # noqa: E402
from middagsfynd.models import Price  # noqa: E402
from middagsfynd.render import cravings, info_lines  # noqa: E402
from middagsfynd.stores.erbjudanden import load_rules, menu_prices  # noqa: E402
from middagsfynd.stores.ica import IcaAdapter, ica_row, parse_offers  # noqa: E402
from middagsfynd.stores.willys import price_product  # noqa: E402
from middagsfynd.models import StoreRef  # noqa: E402
from datetime import date, datetime, timezone  # noqa: E402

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


def ica_offer(id_, name, brand, pack, info, pm, regular, traits=(), valid="2999-01-01T00:00:00"):  # långt fram, så att testerbjudandena aldrig går ut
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


RULES = load_rules(os.path.join(ROOT, "data"))


def matched(name, detail="", kg=0, price=20, regular=30, start="2026-12-21", **more):
    return menu_prices([[name, detail, kg, regular, price, None, "2026-12-27", None, more.get("starts")]], RULES, start, "2026-12-27")


def test_offers_are_only_matched_to_the_right_product():
    for name, detail, item in (("Ekologiska morötter i påse", "ICA, 1 kg", "morot"), ("Fryst torskfilé i bitar", "Royal Greenland, 375 g", "torsk"),
                               ("Laktosfri Vispgrädde 36%", "Arla, 5 dl", "gradde"), ("Skåneägg", "Stjärnägg, 15 st", "agg"), ("Strömmingsfilé", "400 g", "sill"),
                               ("Tofu naturell", "ICA, 400 g", "tofu"), ("Chorizo", "ICA, 300 g", "chorizo"), ("Citroner", "160-200 g", "citron")):
        assert list(matched(name, detail)) == [item], name
    for name, detail in (("Överraskningsägg", "Kinder, 12 st"), ("Citronmuffins", "Hägges, 200 g"), ("Prinskorv vegansk", "Peas of Heaven, 250 g"),
                         ("Paprika", "Pringles, 165 g"), ("Potatiskroketter", "ICA, 600 g"), ("Surströmmingsfilé", "300 g"), ("Veg Mild Chorizo", "300 g"),
                         ("Kebabpaj", "Felix, 210 g"), ("Kolsyrat vatten citron", "330 ml"), ("Majskakor", "130 g")):
        assert matched(name, detail) == {}, name


def test_offers_count_the_packs_the_recipe_needs():
    assert matched("Prinskorv", "Scan, 300 g", price=25, regular=30)["prins"][:3] == ["3 × Prinskorv, Scan, 300 g", 90, 75]
    assert matched("Prinskorv", "Matriket, 900 g")["prins"][1:3] == [30, 20]
    assert matched("Gul lök", "", kg=1, price=7, regular=11)["lok"][1:3] == [11, 7]
    assert matched("Fläskkarré", "Ca 1 kg", kg=1, price=70, regular=90)["karre"][1:3] == [90, 70]  # hela biten
    assert matched("Kassler", "", kg=1, price=70, regular=90)["kassler"][1:3] == [45, 35]
    assert matched("Prinskorv", "Scan") == {}  # okänd storlek: hellre ingen träff
    assert matched("Jasminris", "Regal Thai, 5 kg") == {}


def test_offers_outside_the_week_or_too_good_to_be_true_are_left_out():
    assert matched("Gurka", "ICA, st", start="2026-12-28") == {}
    assert matched("Gurka", "ICA, st", starts="2027-01-04") == {}
    assert matched("Ansjovis", "Abba, 125 g", price=1) == {}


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


# --- Sök, plats och fler kedjor ---

AX = {"code": "1_ST", "name": "Bryggkaffe Mellanrost", "productLine2": "GEVALIA, 450g", "priceValue": 69.9, "priceUnit": "kr/st",
      "outOfStock": False, "googleAnalyticsCategory": "skafferi|kaffe|bryggkaffe", "comparePrice": "155,33 kr", "comparePriceUnit": "kg",
      "potentialPromotions": [{"campaignType": "GENERAL", "qualifyingCount": 2, "conditionLabel": "2 för", "rewardLabel": "99,00",
                               "price": {"value": 49.5}, "validUntil": 1797807599000}]}
CG = {"id": "1_ST", "name": "Bryggkaffe Mellanrost", "subtitle": "450G GEVALIA", "superCategory": "Skafferiet", "category": "Kaffe, te & choklad",
      "bfCategory": "Bryggkaffe", "productStoreDetails": {"prices": {
          "ordinaryPrice": {"price": 71.95, "unit": "PCE", "comparativePrice": 159.89, "comparativePriceUnit": "KGM"},
          "promotions": [{"membersOnly": True, "to": "2026-12-20T23:59:00+01:00", "minQuantity": 2, "value": 99,
                          "minAmount": None, "priceDetails": {"price": 49.5}},
                         {"membersOnly": False, "minAmount": 500, "minQuantity": None, "value": 10, "priceDetails": {"price": 10}}]}}}


def test_catalog_parsers():
    a, c = catalog.parse_axfood(AX), catalog.parse_citygross(CG)
    assert (a["ord"], a["off"], a["mem"], a["cond"], a["until"]) == (69.9, 49.5, None, "2 för 99 kr", "2026-12-20")
    # medlemspriset räknas, men inte kupongen som kräver köp för 500 kr
    assert (c["ord"], c["off"], c["mem"], c["cond"]) == (71.95, None, 49.5, "2 för 99 kr")
    assert catalog.parse_axfood({**AX, "outOfStock": True}) is None
    assert catalog.parse_axfood({**AX, "googleAnalyticsCategory": "dryck|ol-cider-och-vin|ol"}) is None


def test_search_merges_same_product():
    d = catalog.build_search({"hemkop": [catalog.parse_axfood(AX)], "citygross": [catalog.parse_citygross(CG)]}, "2026-12-19", {})
    assert len(d["v"]) == 1 and [o[0] for o in d["v"][0][4]] == [0, 1]


def test_willys_visit_hours():
    at = lambda h, m: catalog.open_now("willys", datetime(2026, 12, 21, h, m, tzinfo=timezone.utc))  # noqa: E731
    assert at(4, 15) and at(8, 44) and not at(3, 59) and not at(8, 45) and not at(18, 0)
    assert catalog.open_now("hemkop")


def test_catalog_match_ignores_word_order():
    p = catalog.parse_citygross({**CG, "name": "Fusilli Pasta", "subtitle": "500G MONTE CASTELLO"})
    assert match([p], [{"name_starts": "Fusilli Pasta", "line2_contains": "MONTE CASTELLO", "count": 1, "kg": None}]).ord == 71.95
    assert match([p], [{"name_starts": "Fusilli Pasta", "line2_contains": "GARANT", "count": 1, "kg": None}]) is None


def test_same_product_is_found_under_the_other_chains_name():
    a = catalog.parse_axfood({**AX, "code": "9_ST", "name": "Tofu Fast Naturell", "productLine2": "GARANT EKO, 400g"})
    c = catalog.parse_citygross({**CG, "id": "9_ST", "name": "Ekologisk Tofu", "subtitle": "400G GARANT EKO"})
    rule = [{"name_starts": "Tofu Fast", "line2_contains": "GARANT EKO, 400g", "count": 1, "kg": None}]
    assert match([c], rule) is None
    share_names({"hemkop": [a], "citygross": [c]})
    assert match([c], rule).label.startswith("Ekologisk Tofu")


LIDL = {"productId": 7, "title": "Ost- & broccolipaj", "regions": [1, 2, 3, 4, 5, 6, 7], "brand": {"name": "CHEF SELECT"},
        "storeStartDate": 1797807600, "storeEndDate": 1798412399,  # 21/12-27/12
        "keyfacts": {"wonCategoryPrimary": "Världar i nöd/Mat och nära mat/Djupfryst mat", "description": "<ul><li>Olika sorter</li></ul>"},
        "regionsPrices": {"1": {"currentPrice": {"price": 55, "discount": {"discountText": "3 för:", "deletedPrice": 70.68},
                                                 "basePrice": {"text": "83,33 kr/kg"}, "packaging": {"text": "220 g"}, "endDate": "2026-12-27T22:59:59Z"}}}}


def test_lidl_offers():
    day = date(2026, 12, 20)
    p = catalog.parse_lidl(LIDL, day)
    assert (p["ord"], p["off"], p["mem"], p["until"], p["cond"]) == (23.56, 18.33, None, "2026-12-27", "3 för 55 kr, från 21/12")
    assert p["line2"] == "Chef Select, 220 g" and p["cmpu"] == "kg"
    assert catalog.parse_lidl(LIDL, date(2026, 12, 21))["cond"] == "3 för 55 kr"
    assert catalog.parse_lidl(LIDL, date(2026, 12, 28)) is None  # har gått ut
    plus = {**LIDL, "regionsPrices": {"1": {"currentLidlPlusPrice": {"price": {"price": 7.9, "oldPrice": 12.9, "basePrice": {"text": "/kg"},
                                                                              "endDate": "2026-12-27T22:59:59Z"}}}}}
    p = catalog.parse_lidl(plus, date(2026, 12, 21))
    assert (p["kg"], p["ord"], p["off"], p["mem"]) == (True, 12.9, None, 7.9)
    beer = {**LIDL, "keyfacts": {"wonCategoryPrimary": "Världar i nöd/Mat och nära mat/Vin, öl & sprit/Öl"}}
    assert catalog.parse_lidl(beer, day) is None
    html = f'<div data-grid-data="{__import__("html").escape(json.dumps(LIDL))}"></div>'
    assert catalog.lidl_rows(html) == [LIDL]


def test_small_ica_stores_are_marked_and_old_ones_dropped(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog.requests.Session, "get", lambda *a, **k: (_ for _ in ()).throw(catalog.requests.ConnectionError("nere")))
    row = lambda until: ["Gurka", "ICA, st", 0, 15, 10, None, until, None]  # noqa: E731
    for sid, fmt, until in (("1", "maxi", "2999-01-01"), ("2", "nara", "2999-01-01"), ("3", "nara", "2020-01-01")):
        (tmp_path / f"{sid}.json").write_text(json.dumps({"n": sid, "lat": 1, "lon": 2, "t": "", "f": fmt, "v": [row(until)]}), encoding="utf-8")
    index = catalog.fetch_ica(str(tmp_path), ["maxi"], lambda *a: None)
    assert [(r[0], r[5]) for r in index] == [("1", 0), ("2", 1)]
    write_ica(str(tmp_path), str(tmp_path / "ut"), index, RULES, ("2026-12-21", "2026-12-27"))
    assert json.loads((tmp_path / "ut" / "2.json").read_text(encoding="utf-8"))["m"]["gurka"][1:3] == [15, 10]


def test_old_catalog_drops_expired_offers(tmp_path):
    p = catalog.parse_axfood(AX)
    cached_catalogs(str(tmp_path), ["hemkop"], date(2026, 12, 19), {"hemkop": [p]}, lambda *a: None)
    old = cached_catalogs(str(tmp_path), ["hemkop"], date(2026, 12, 22), {}, lambda *a: None)["hemkop"][0]
    assert old["ord"] == 69.9 and old["off"] is None
    assert cached_catalogs(str(tmp_path), ["hemkop"], date(2026, 12, 30), {}, lambda *a: None) == {}


def test_ica_search_rows():
    rows = {r[0]: r for r in map(ica_row, parse_offers(ica_html(ICA_OFFERS)))}
    assert rows["Bregott"][3:] == [48.9, None, 35.0, "2999-01-01", "2 för 70 kr"]
    assert rows["Brysselkål"][2] == 1 and rows["Fläskfärs"][4] == 49.9


def test_alcohol_and_nicotine_are_left_out():
    for name in ("Folköl 3,5%", "Öl", "Cider Päron", "Vitt snus Mint", "Nikotinfritt snus", "Lätt Vinglögg Röd 2,2%", "Granatäpple 2,2% Glögg"):
        assert catalog.restricted(name), name
    for name in ("Vetemjöl", "Mjöl", "Bratwurst GÖL korv ölkorv", "Toalettpapper 3 Lager", "Oxfond med Rödvin", "Röd Rom Finkornig", "Glögg Alkoholfri", "Vinäger", "Kaffe"):
        assert not catalog.restricted(name), name


def test_recipes_are_complete_and_cover_the_cravings():
    data = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    recipes, items, rules = (json.load(open(os.path.join(data, f"{f}.json"), encoding="utf-8"))
                             for f in ("recipes", "items", "willys_products"))
    for r in recipes.values():
        assert set(r["need"]) <= set(items) and set(r["need"]) <= set(rules), r["title"]
        assert all(f > 0 for f in r["need"].values()) and r["steps"] and r["ingredients"]
    wanted = {w for r in recipes.values() for w in cravings(r)}
    assert {"Kyckling", "Kebab", "Torsk", "Lax", "Nötkött", "Fläsk", "Korv", "Vegetariskt"} <= wanted
    assert sum(bool(r.get("lux")) for r in recipes.values()) >= 7


def test_same_day_rebuild_does_not_fetch_again(tmp_path):
    (tmp_path / "hemkop.json").write_text(json.dumps({"date": date.today().isoformat(), "v": []}), encoding="utf-8")
    (tmp_path / "citygross.json").write_text(json.dumps({"date": "2026-01-01", "v": []}), encoding="utf-8")
    assert fetched_today(str(tmp_path), "hemkop")
    assert not fetched_today(str(tmp_path), "citygross") and not fetched_today(str(tmp_path), "willys")


def test_willys_has_its_own_section_names_and_renamed_sections_refetch(tmp_path):
    """Willys bytte namn på kött-avdelningen. En gammal lista får inte återanvändas samma dag."""
    import json as _json
    from datetime import date as _date
    from middagsfynd import catalog
    from middagsfynd.__main__ import fetched_today, cached_catalogs
    assert "kott-chark-och-fagel" in catalog.categories("willys")
    assert "kott-fagel-och-chark" in catalog.categories("hemkop")
    (tmp_path / "willys.json").write_text(_json.dumps({"date": _date.today().isoformat(), "v": []}), encoding="utf-8")
    assert not fetched_today(str(tmp_path), "willys")
    cached_catalogs(str(tmp_path), ["willys"], _date.today(), {"willys": []}, print)
    assert fetched_today(str(tmp_path), "willys")


def test_ica_sortiment_ordinarie_erbjudande_och_stammis():
    from middagsfynd.ica_sortiment import parse
    vara = {"id": "1", "n": "Salsa 230g", "b": "Santa Maria", "s": "0.23kg", "o": "23.60", "a": True, "al": False,
            "c": ["Skafferi"], "pr": [], "u": {"price": {"amount": "102.61"}, "unitName": "PER_1KG"}}
    assert parse(vara, "2027-01-03") == ["Salsa 230g", "Santa Maria, 0.23kg", 0, 23.6, None, None, None, None, 102.61, "kg"]
    assert parse({**vara, "pr": ["2 för 32 kr"]}, "2027-01-03")[4:8] == [16.0, None, "2027-01-03", "2 för 32 kr"]
    stammis = parse({**vara, "pp": "15.00", "pr": ["Stammis 15 kr/st -- Max 2 erbj/hushåll"]}, "2027-01-03")
    assert stammis[4:8] == [None, 15.0, "2027-01-03", "Max 2 erbj/hushåll"]
    assert parse({**vara, "c": ["Tobak"]}, "2027-01-03") is None
    assert parse({**vara, "a": False}, "2027-01-03") is None


def test_hela_sortimentet_ersatter_butikens_erbjudanden_i_soket_men_inte_i_menyn(tmp_path):
    from middagsfynd.__main__ import full_range, write_ica
    src, dest = tmp_path / "src", tmp_path / "dest"
    src.mkdir()
    (src / "1003735.json").write_text(json.dumps({"n": "Maxi", "v": []}), encoding="utf-8")
    (tmp_path / "ica_sortiment.json").write_text(json.dumps({"date": "2027-01-04", "store": "1003735", "v": [["Kaffe"]]}))
    full = full_range(str(tmp_path), date(2027, 1, 11))
    write_ica(str(src), str(dest), [["1003735"]], load_rules(os.path.join(ROOT, "data")), ("2027-01-04", "2027-01-10"), full)
    ut = json.loads((dest / "1003735.json").read_text(encoding="utf-8"))
    assert ut["v"] == [["Kaffe"]] and ut["full"] == "2027-01-04" and ut["m"] == {}
    assert full_range(str(tmp_path), date(2027, 3, 6)) == {}
