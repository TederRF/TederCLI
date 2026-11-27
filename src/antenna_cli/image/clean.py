"""Make a traced outline manufacturable for a given fabrication class."""

from __future__ import annotations

from typing import Any

from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..errors import invalid
from ..schemas import FAB_RULES, FabClass


def _vertex_count(g: BaseGeometry) -> int:
    polys = g.geoms if isinstance(g, MultiPolygon) else [g]
    return sum(len(p.exterior.coords) + sum(len(r.coords) for r in p.interiors) for p in polys)


def clean_polygon(
    geom: BaseGeometry,
    fab_class: FabClass,
    *,
    simplify_factor: float = 1.0,
) -> tuple[BaseGeometry, dict[str, Any]]:
    """Repair, simplify and remove features below the fab minimum trace or gap.

    `simplify_factor` scales the simplification tolerance (the Student mesh logic raises it).
    Returns the cleaned geometry (millimetres) and a report of what changed.
    """
    min_trace, min_gap = FAB_RULES[fab_class]
    area0 = geom.area
    report: dict[str, Any] = {"vertices_before": _vertex_count(geom)}
    g = geom.buffer(0)
    tol = min(min_trace, min_gap) / 4 * simplify_factor
    g = g.simplify(tol, preserve_topology=True)
    # Opening removes protrusions narrower than the minimum trace width.
    g_open = g.buffer(-min_trace / 2, join_style="mitre", mitre_limit=2.0).buffer(
        min_trace / 2, join_style="mitre", mitre_limit=2.0
    )
    # Closing fills gaps narrower than the minimum gap.
    g_close = g_open.buffer(min_gap / 2, join_style="mitre", mitre_limit=2.0).buffer(
        -min_gap / 2, join_style="mitre", mitre_limit=2.0
    )
    g = g_close.buffer(0)
    if g.is_empty:
        raise invalid(
            "outline vanishes after removing features below the fabrication minimum; "
            "make the outline larger or use a finer fabrication class",
            "OUTLINE_TOO_FINE",
        )
    # Keep the largest connected part; tiny leftovers are not manufacturable antennas.
    if isinstance(g, MultiPolygon):
        parts = sorted(g.geoms, key=lambda p: p.area, reverse=True)
        report["pieces_dropped"] = len(parts) - 1
        g = parts[0]
    # Drop sliver holes below the mesh-relevant minimum.
    min_hole = (2 * min_gap) ** 2
    if isinstance(g, Polygon) and g.interiors:
        holes = [r for r in g.interiors if Polygon(r).area >= min_hole]
        report["holes_dropped"] = len(g.interiors) - len(holes)
        g = Polygon(g.exterior, holes)
    g = unary_union(g)
    report["vertices_after"] = _vertex_count(g)
    report["area_changed_pct"] = round(100 * abs(g.area - area0) / area0, 3) if area0 else 0.0
    report["simplify_tolerance_mm"] = round(tol, 5)
    return g, report
