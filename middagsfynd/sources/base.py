from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import Location, Price, StoreRef

SOURCES: dict[str, type["OfferSource"]] = {}


def register_source(name: str):
    def deco(cls):
        cls.name = name
        SOURCES[name] = cls
        return cls
    return deco


class OfferSource(ABC):
    name = "base"

    def __init__(self, config: dict, log=print):
        self.config = config
        self.log = log

    @abstractmethod
    def apply(self, prices: dict[str, dict[str, Price]], stores: list[StoreRef],
              location: Location) -> dict[str, dict[str, Price]]:
        """Tar emot {butik-id: {vara: Price}} och returnerar samma struktur, eventuellt med lägre priser."""


def get_source(cfg: dict, log=print) -> OfferSource:
    try:
        return SOURCES[cfg["type"]](cfg, log)
    except KeyError:
        raise SystemExit(f"Okänd erbjudandekälla '{cfg.get('type')}'. Finns: {', '.join(SOURCES) or 'inga ännu'}")
