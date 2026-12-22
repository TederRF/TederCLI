from __future__ import annotations

from ..errors import invalid
from .base import Cancelled, Engine, SolveResult

__all__ = ["Cancelled", "Engine", "SolveResult", "get_engine"]

#: The only solver: Ansys HFSS through PyAEDT.
ENGINE_NAME = "hfss"


def get_engine(name: str = ENGINE_NAME) -> Engine:
    if name == ENGINE_NAME:
        from .hfss import HfssEngine

        return HfssEngine()
    raise invalid(f"unknown engine {name!r}; the only engine is 'hfss'", "UNKNOWN_ENGINE")
