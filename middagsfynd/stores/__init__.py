"""Butiksadaptrar. Importera nya adaptrar här så att de registreras."""
from .base import ADAPTERS, StoreAdapter, get_adapter, register  # noqa: F401
from . import willys, ica  # noqa: F401  (registrerar "willys" och "ica")

# Framtida kedjor, t.ex.:
# from . import coop, lidl, hemkop
