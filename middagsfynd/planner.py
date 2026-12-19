"""Väljer veckans middagar utifrån vad som är på erbjudande."""
from __future__ import annotations

import math

from .models import Price


def best_prices(prices: dict[str, dict[str, Price]], use_offers: bool = True) -> dict[str, tuple[float, float]]:
    """{vara: (lägsta pris med erbjudanden, lägsta ordinarie pris)} över alla butiker."""
    out: dict[str, tuple[float, float]] = {}
    for per_store in prices.values():
        for k, p in per_store.items():
            b, o = p.best(offers=use_offers), p.ord
            cur = out.get(k)
            out[k] = (min(b, cur[0]), min(o, cur[1])) if cur else (b, o)
    return out


def score_recipe(r: dict, bp: dict) -> tuple[float, float]:
    """(besparing tack vare erbjudanden, kostnad) för en rätt."""
    saving = cost = 0.0
    for k, f in r["need"].items():
        if k not in bp:
            return (-1e9, 1e9)  # vara saknas i alla butiker – välj inte rätten
        cost += f * bp[k][0]
        saving += f * (bp[k][1] - bp[k][0])
    return saving, cost


# Vegetariska rätters huvudråvara. Övriga rätter räknas efter första varan i receptet som är kött eller fisk.
VEG_MAINS = ("halloumi tofu vegofars linser kikarter svartb vitabonor kidney feta blomkal aubergine pumpa champ spenat "
             "agg broccoli mozz vasterb grana mjol").split()
MEATS = ("kyck kfars lar klubba kebab not burgare notgryta lovbiff flaskfil flask flaskgryta kassler kotlett karre revben skinka falu "
         "prins isterband chorizo grillkorv lammfars renskav lax torsk torskrygg fiskp sill sej rodspatta roktlax kallax "
         "tonfisk ansjovis sidflask blodpud bacon").split()
LONG = 75  # minuter: längre kok hamnar på helgen, högst ett i veckan


def main_item(recipe: dict) -> str:
    """Huvudråvaran, så att veckan inte får tre rätter på samma sak."""
    need = recipe["need"]
    return next((k for k in (VEG_MAINS if recipe["protein"] == "veg" else MEATS) if k in need), next(iter(need)))


def _weekend(keys: list[str], recipes: dict) -> list[str]:
    """Flyttar ett långkok till lördag eller söndag, den dag som ger minst upprepning."""
    i = next((i for i, k in enumerate(keys[:5]) if recipes[k]["minutes"] > LONG), None)
    if i is None or len(keys) < 7:
        return keys

    def moved(d):
        out = keys[:]
        out[i], out[d] = out[d], out[i]
        return out
    repeats = lambda ks: sum(recipes[a]["protein"] == recipes[b]["protein"] for a, b in zip(ks, ks[1:]))  # noqa: E731
    return min(moved(5), moved(6), key=repeats)


def _order(keys: list[str], recipes: dict) -> list[str]:
    """Sprider ut proteinerna så att samma sort inte kommer två dagar i rad."""
    left, out = keys[:], []
    while left:
        prev = recipes[out[-1]]["protein"] if out else None
        nxt = next((k for k in left if recipes[k]["protein"] != prev), left[0])
        out.append(nxt)
        left.remove(nxt)
    return out


def plan_week(recipes: dict, prices: dict, cfg: dict, log=print) -> tuple[list[str], dict]:
    n = cfg.get("household", {}).get("dinners_per_week", 7)
    max_p = cfg.get("planner", {}).get("max_per_protein", 2)
    use_offers = cfg.get("planner", {}).get("use_offers", True)
    bp = best_prices(prices, use_offers)
    scored = {k: score_recipe(r, bp) for k, r in recipes.items()}
    # Högst besparing först, sedan billigast
    ranked = sorted(recipes, key=lambda k: (-scored[k][0], scored[k][1]))
    chosen, per_protein, mains = [], {}, set()
    for k in ranked:
        p, m = recipes[k]["protein"], main_item(recipes[k])
        slow = recipes[k]["minutes"] > LONG
        if scored[k][0] < -1e8 or per_protein.get(p, 0) >= max_p or m in mains:
            continue
        if slow and any(recipes[c]["minutes"] > LONG for c in chosen):
            continue
        chosen.append(k)
        mains.add(m)
        per_protein[p] = per_protein.get(p, 0) + 1
        if len(chosen) == n:
            break
    for k in ranked:  # fyll på om reglerna gav för få
        if len(chosen) >= n:
            break
        if k not in chosen and scored[k][0] > -1e8:
            chosen.append(k)
    cut = sorted((scored[k][0] for k in recipes), reverse=True)[max(0, len(recipes) // 3 - 1)]
    flags = {k: scored[k][0] >= max(10, cut) for k in recipes}  # bara de tydligaste fynden
    log("  Veckans val: " + ", ".join(f"{recipes[k]['title']} (−{math.floor(scored[k][0])} kr)" for k in chosen))
    return _weekend(_order(chosen, recipes), recipes), flags
