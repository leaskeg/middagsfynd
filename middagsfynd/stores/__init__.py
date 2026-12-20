"""Butiksadaptrar. Importera nya adaptrar här så att de registreras."""
from .base import ADAPTERS, StoreAdapter, get_adapter, register  # noqa: F401
from . import willys, ica, katalog, erbjudanden  # noqa: F401  (registrerar adaptrarna)
