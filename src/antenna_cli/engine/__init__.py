from __future__ import annotations

from ..errors import invalid
from .base import Cancelled, Engine, SolveResult
from .fake import FakeEngine

__all__ = ["Cancelled", "Engine", "FakeEngine", "SolveResult", "get_engine"]


def get_engine(name: str) -> Engine:
    if name == "fake":
        return FakeEngine()
    if name == "hfss":
        from .hfss import HfssEngine

        return HfssEngine()
    raise invalid(f"unknown engine {name!r}; use 'hfss' or 'fake'", "UNKNOWN_ENGINE")
