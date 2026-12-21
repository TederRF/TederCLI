"""Stable plugin API for antenna family packages.

A third-party family should import from `antenna_cli.sdk`, not from internal modules:

    from antenna_cli.sdk import Family, Design, Spec, Substrate, make_design, rect

The host checks `API_VERSION` and refuses incompatible major versions.
"""

from __future__ import annotations

from typing import Any

from shapely.geometry.base import BaseGeometry

from .drc import check_design, require_valid
from .families.base import (
    FEED_MIN_LENGTH_MM,
    Family,
    board_or_error,
    feed_width_mm,
    full_ground,
    inset_margin_mm,
    make_design,
)
from .geometry import from_models, rect, to_models
from .mesh import estimate_mesh, fit_to_budget
from .schemas import Design, PolygonModel, Spec, Substrate, Via
from .synth import equations

API_VERSION = 1


def build_and_check(
    family: Family, spec: Spec, substrate: Substrate, *, outline: BaseGeometry | None = None
) -> dict[str, Any]:
    """Convenience helper used by family self-tests."""
    design = family.build(spec, substrate, outline=outline)
    drc = check_design(design)
    mesh = estimate_mesh(design)
    f0 = family.f0_model(design)
    return {"design": design, "drc": drc, "mesh": mesh.to_dict(), "f0_model_ghz": f0}


__all__ = [
    "API_VERSION",
    "FEED_MIN_LENGTH_MM",
    "Design",
    "Family",
    "PolygonModel",
    "Spec",
    "Substrate",
    "Via",
    "board_or_error",
    "build_and_check",
    "check_design",
    "equations",
    "estimate_mesh",
    "feed_width_mm",
    "full_ground",
    "fit_to_budget",
    "from_models",
    "inset_margin_mm",
    "make_design",
    "rect",
    "require_valid",
    "to_models",
]
