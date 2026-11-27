"""Family registry: built-in families plus third-party entry points."""

from __future__ import annotations

import logging
from functools import lru_cache
from importlib.metadata import entry_points

from ..errors import not_found
from .base import Family
from .broadband import AntipodalVivaldi, DiscMonopole, NotchedDiscMonopole, SierpinskiMonopole
from .compact import MeanderMonopole, PrintedIFA
from .cp import TruncatedCornerPatch
from .dipole import AntipodalBowtie, AntipodalDipole
from .image_based import ImageGroundCut, ImageRadiator, ImageSlot
from .monopole import PrintedMonopole
from .patch import (
    CircularPatch,
    EShapedPatch,
    RectPatch,
    ShortedPatch,
    TriangularPatch,
    USlotPatch,
)
from .slot import MicrostripSlot

log = logging.getLogger(__name__)
ENTRY_POINT_GROUP = "antenna_cli.families"

_BUILTIN: tuple[type[Family], ...] = (
    RectPatch,
    CircularPatch,
    ShortedPatch,
    USlotPatch,
    TriangularPatch,
    EShapedPatch,
    PrintedMonopole,
    MicrostripSlot,
    ImageRadiator,
    ImageSlot,
    ImageGroundCut,
    AntipodalDipole,
    AntipodalBowtie,
    AntipodalVivaldi,
    DiscMonopole,
    NotchedDiscMonopole,
    SierpinskiMonopole,
    PrintedIFA,
    MeanderMonopole,
    TruncatedCornerPatch,
)


@lru_cache(maxsize=1)
def families() -> dict[str, Family]:
    found: dict[str, Family] = {cls.id: cls() for cls in _BUILTIN}
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        if ep.name in found:
            continue  # built-ins win; entry points for them are metadata only
        try:
            cls = ep.load()
            inst = cls()
            if not isinstance(inst, Family):
                raise TypeError(f"{ep.value} is not a Family")
            found[inst.id] = inst
        except Exception:  # a broken plugin must not break the CLI
            log.warning("could not load family plugin %s", ep.name, exc_info=True)
    return found


def get_family(family_id: str) -> Family:
    try:
        return families()[family_id]
    except KeyError:
        raise not_found(
            f"unknown family {family_id!r}", "UNKNOWN_FAMILY", known=sorted(families())
        ) from None


def reset_cache() -> None:
    families.cache_clear()
