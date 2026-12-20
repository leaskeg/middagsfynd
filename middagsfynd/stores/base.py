"""Grunden för alla butiksadaptrar.

Ny butikskedja? Skapa en fil i middagsfynd/stores/, ärv StoreAdapter, dekorera
klassen med @register("namn") och lägg till butiken i config.json med
"adapter": "namn". Inget annat i projektet behöver ändras.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date

from ..models import Location, Price, StoreRef

ADAPTERS: dict[str, type["StoreAdapter"]] = {}


def register(name: str):
    def deco(cls):
        cls.name = name
        ADAPTERS[name] = cls
        return cls
    return deco


class StoreAdapter(ABC):
    name = "base"
    chain = ""
    member_program = ""
    member_badge = ""

    def __init__(self, store: StoreRef, data_dir: str, log=print):
        self.store = store
        self.data_dir = data_dir
        self.log = log
        self.catalog: list[dict] | None = None  # kedjans sortiment från catalog.py, om det hämtats
        self.week: tuple[str, str | None] = (date.today().isoformat(), None)  # dagarna menyn gäller

    @abstractmethod
    def prices(self, item_keys: list[str], base: dict[str, Price]) -> dict[str, Price]:
        """Returnerar veckans pris per vara. 'base' är senast kända priser (fallback)."""

    @classmethod
    def find_stores(cls, location: Location) -> list[StoreRef]:
        """Valfritt: hitta kedjans butiker nära en plats. Används när location.auto_find_stores är på."""
        return []


def get_adapter(store: StoreRef, data_dir: str, log=print) -> StoreAdapter:
    try:
        cls = ADAPTERS[store.adapter]
    except KeyError:
        raise SystemExit(f"Okänd butiksadapter '{store.adapter}'. Finns: {', '.join(ADAPTERS)}")
    store.chain = store.chain or cls.chain
    store.member_program = store.member_program or cls.member_program
    store.member_badge = store.member_badge or cls.member_badge
    return cls(store, data_dir, log)
