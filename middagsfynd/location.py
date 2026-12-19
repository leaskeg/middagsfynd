"""Plats och butiksval.

Idag: butikerna står i config.json och "location.city" visas i appen.
Förberett för:
  * auto_find_stores: varje adapter kan hitta sina butiker via find_stores(location)
    (Willys stöder redan ort-sökning).
  * Exakt position: sätt lat/lon i config, eller låt appen skicka position
    (navigator.geolocation) till en framtida server som kör build med dessa värden.
  * Geokodning av ort till koordinater: implementera geocode() med valfri tjänst.
"""
from __future__ import annotations

from math import asin, cos, radians, sin, sqrt

from .models import Location, StoreRef
from .stores import ADAPTERS


def from_config(cfg: dict) -> Location:
    c = cfg.get("location") or {}
    return Location(city=c.get("city"), lat=c.get("lat"), lon=c.get("lon"), radius_km=c.get("radius_km") or 10)


def geocode(city: str) -> tuple[float, float] | None:
    """Framtid: översätt ort till koordinater (t.ex. med Nominatim/OpenStreetMap). Inte aktiverat."""
    return None


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(radians, (*a, *b))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * asin(sqrt(h))


def stores_from_config(cfg: dict) -> list[StoreRef]:
    out = []
    for s in cfg.get("stores", []):
        params = {k: v for k, v in s.items() if k not in {"id", "adapter", "name", "label", "note"}}
        out.append(StoreRef(id=s["id"], adapter=s["adapter"], name=s["name"], label=s.get("label", ""),
                            note=s.get("note", ""), params=params))
    return out


def resolve_stores(cfg: dict, log=print) -> list[StoreRef]:
    stores = stores_from_config(cfg)
    loc = from_config(cfg)
    if (cfg.get("location") or {}).get("auto_find_stores"):
        for name, cls in ADAPTERS.items():
            try:
                found = cls.find_stores(loc)
            except Exception as e:  # noqa: BLE001 – en trasig kedja ska inte stoppa resten
                log(f"  {name}: kunde inte söka butiker ({e})")
                continue
            known = {s.id for s in stores}
            stores += [s for s in found if s.id not in known]
    return stores
