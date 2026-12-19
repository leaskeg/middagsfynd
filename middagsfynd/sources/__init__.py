"""Extra källor till erbjudanden och rabatter utöver butikernas egna sidor.

En källa får in veckans priser från alla butiker (från adaptrarna) och kan
sänka dem, t.ex. med rabattkoder, reklamblad eller prisjämförelsetjänster.

Ny källa:
    from .base import OfferSource, register_source

    @register_source("min_kalla")
    class MinKalla(OfferSource):
        def apply(self, prices, stores, location):
            ...  # ändra prices[store_id][item_key] och returnera prices

och lägg till {"type": "min_kalla"} under "offer_sources" i config.json.
Kontrollera alltid källans användarvillkor innan du hämtar data automatiskt.
"""
from .base import SOURCES, OfferSource, register_source, get_source  # noqa: F401
