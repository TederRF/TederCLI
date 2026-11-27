"""Shapely <-> schema conversion helpers."""

from __future__ import annotations

from collections.abc import Iterable

from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from .schemas import PolygonModel


def to_models(geom: BaseGeometry) -> list[PolygonModel]:
    """Convert a (multi)polygon into schema polygons, dropping empty parts."""
    parts: Iterable[Polygon]
    if geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        parts = [geom]
    elif isinstance(geom, MultiPolygon):
        parts = list(geom.geoms)
    else:
        parts = [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)]
    out: list[PolygonModel] = []
    for p in parts:
        if p.is_empty:
            continue
        out.append(
            PolygonModel(
                exterior=[(float(x), float(y)) for x, y in p.exterior.coords[:-1]],
                holes=[[(float(x), float(y)) for x, y in r.coords[:-1]] for r in p.interiors],
            )
        )
    return out


def from_models(models: Iterable[PolygonModel]) -> BaseGeometry:
    """Union of schema polygons as a shapely geometry (empty Polygon if none)."""
    polys = [Polygon(m.exterior, m.holes) for m in models if len(m.exterior) >= 3]
    if not polys:
        return Polygon()
    from shapely.ops import unary_union

    return unary_union(polys)


def rect(x0: float, y0: float, x1: float, y1: float) -> Polygon:
    return Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
