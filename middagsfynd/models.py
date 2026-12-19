"""Gemensamma datatyper. Allt som skickas mellan butiker, planerare och app går via dessa."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional


@dataclass
class Location:
    """Var användaren handlar. Antingen en ort (city) eller exakta koordinater (lat/lon)."""
    city: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    radius_km: float = 10

    @property
    def has_coords(self) -> bool:
        return self.lat is not None and self.lon is not None


@dataclass
class StoreRef:
    """En fysisk butik eller en butiksgrupp med samma priser."""
    id: str
    adapter: str
    name: str
    label: str = ""
    chain: str = ""          # används för medlemsprogram, t.ex. "willys" eller "ica"
    member_program: str = "" # visas i appen, t.ex. "Willys Plus"
    member_badge: str = ""   # t.ex. "Plus-pris"
    note: str = ""
    params: dict = field(default_factory=dict)  # butiksspecifikt: store_id, slug, ...


@dataclass
class Price:
    """Priset för EN förpackning av en vara i en butik.

    ord   = ordinarie pris
    off   = erbjudande som gäller alla
    mem   = medlemspris (Plus/Stammis)
    until = sista dag erbjudandet gäller (YYYY-MM-DD)
    cond  = villkor, t.ex. "2 för 15 kr"
    source = var priset kommer ifrån ("live", "baspris", ...)
    """
    label: str
    ord: float
    off: Optional[float] = None
    mem: Optional[float] = None
    until: Optional[str] = None
    cond: Optional[str] = None
    source: str = "live"

    def best(self, offers: bool = True, member: bool = True) -> float:
        vals = [self.ord]
        if offers and self.off is not None:
            vals.append(self.off)
        if offers and member and self.mem is not None:
            vals.append(self.mem)
        return min(vals)

    def to_app(self) -> list:
        return [self.label, self.ord, self.off, self.mem, self.until, self.cond]

    def asdict(self) -> dict:
        return asdict(self)
