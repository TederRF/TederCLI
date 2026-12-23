"""Make a traced outline manufacturable for a given fabrication class."""

from __future__ import annotations

from typing import Any

from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points, unary_union

from ..errors import AntennaError, ExitCode, invalid
from ..schemas import FAB_RULES, FabClass


def _vertex_count(g: BaseGeometry) -> int:
    polys = g.geoms if isinstance(g, MultiPolygon) else [g]
    return sum(len(p.exterior.coords) + sum(len(r.coords) for r in p.interiors) for p in polys)


def _hole_count(g: BaseGeometry) -> int:
    polys = g.geoms if isinstance(g, MultiPolygon) else [g]
    return sum(len(p.interiors) for p in polys if isinstance(p, Polygon))


def _component_count(g: BaseGeometry) -> int:
    if g.is_empty:
        return 0
    return len(g.geoms) if isinstance(g, MultiPolygon) else 1


def polygon_fidelity(raw: BaseGeometry, cleaned: BaseGeometry) -> dict[str, Any]:
    """Compare a cleaned copper polygon against the raw traced silhouette."""
    raw_valid = raw.buffer(0)
    clean_valid = cleaned.buffer(0)
    raw_area = float(raw_valid.area)
    inter = float(raw_valid.intersection(clean_valid).area)
    union = float(raw_valid.union(clean_valid).area)
    iou = inter / union if union > 0 else 0.0
    added = float(clean_valid.difference(raw_valid).area)
    removed = float(raw_valid.difference(clean_valid).area)
    hausdorff = (
        float(raw_valid.hausdorff_distance(clean_valid))
        if not raw_valid.is_empty and not clean_valid.is_empty
        else 0.0
    )
    return {
        "iou": round(iou, 4),
        "area_changed_pct": round(100 * abs(float(clean_valid.area) - raw_area) / raw_area, 3)
        if raw_area
        else 0.0,
        "hausdorff_mm": round(hausdorff, 4),
        "added_area_mm2": round(added, 4),
        "removed_area_mm2": round(removed, 4),
        "components_raw": _component_count(raw_valid),
        "components_cleaned": _component_count(clean_valid),
        "holes_raw": _hole_count(raw_valid),
        "holes_cleaned": _hole_count(clean_valid),
    }


def bridge_components(g: BaseGeometry, bridge_width_mm: float) -> tuple[BaseGeometry, int]:
    """Connect disconnected polygon islands with minimum-spanning-tree copper bridges."""
    if not isinstance(g, MultiPolygon) or len(g.geoms) <= 1:
        return g, 0
    parts = sorted(g.geoms, key=lambda p: p.area, reverse=True)
    connected = {0}
    remaining = set(range(1, len(parts)))
    bridges: list[BaseGeometry] = []
    half = max(bridge_width_mm, 1e-3) / 2.0
    while remaining:
        best_dist = float("inf")
        best_pair: tuple[int, int] | None = None
        best_pts: tuple[Any, Any] | None = None
        for i in connected:
            for j in remaining:
                p1, p2 = nearest_points(parts[i], parts[j])
                d = float(p1.distance(p2))
                if d < best_dist:
                    best_dist = d
                    best_pair = (i, j)
                    best_pts = (p1, p2)
        if best_pair is None or best_pts is None:
            break
        _, j = best_pair
        p1, p2 = best_pts
        seg = LineString([(p1.x, p1.y), (p2.x, p2.y)]).buffer(
            half, cap_style="round", join_style="round"
        )
        bridges.append(seg)
        connected.add(j)
        remaining.remove(j)
    merged = unary_union([*parts, *bridges]).buffer(0)
    return merged, len(bridges)


def _morph_pass(g: BaseGeometry, eff_trace: float, eff_gap: float) -> BaseGeometry:
    # Opening removes protrusions narrower than the minimum trace width.
    g_open = g.buffer(-eff_trace / 2, join_style="mitre", mitre_limit=2.0).buffer(
        eff_trace / 2, join_style="mitre", mitre_limit=2.0
    )
    # Closing fills gaps narrower than the minimum gap.
    g_close = g_open.buffer(eff_gap / 2, join_style="mitre", mitre_limit=2.0).buffer(
        -eff_gap / 2, join_style="mitre", mitre_limit=2.0
    )
    return g_close.buffer(0)


def _collapse_ring(coords: list[tuple[float, float]], eps: float = 1e-6) -> list[tuple[float, float]]:
    """Remove redundant collinear mid-edge vertices without changing geometry."""
    pts = list(coords[:-1]) if len(coords) > 1 and coords[0] == coords[-1] else list(coords)
    if len(pts) < 3:
        return list(coords)
    out: list[tuple[float, float]] = []
    n = len(pts)
    for i in range(n):
        p0 = pts[(i - 1) % n]
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        dx1, dy1 = p1[0] - p0[0], p1[1] - p0[1]
        dx2, dy2 = p2[0] - p1[0], p2[1] - p1[1]
        cross = abs(dx1 * dy2 - dy1 * dx2)
        scale_len = (dx1 * dx1 + dy1 * dy1) ** 0.5 * (dx2 * dx2 + dy2 * dy2) ** 0.5
        if scale_len <= eps or cross > eps * scale_len:
            out.append(p1)
    if len(out) < 3:
        return list(coords)
    return [*out, out[0]]


def collapse_collinear(geom: BaseGeometry, eps: float = 1e-6) -> BaseGeometry:
    """Collapse collinear vertices across all exterior and hole rings."""
    if geom.is_empty:
        return geom
    if isinstance(geom, Polygon):
        ext = _collapse_ring([(float(x), float(y)) for x, y in geom.exterior.coords], eps)
        holes = [
            _collapse_ring([(float(x), float(y)) for x, y in r.coords], eps) for r in geom.interiors
        ]
        return Polygon(ext, holes).buffer(0)
    if isinstance(geom, MultiPolygon):
        return unary_union([collapse_collinear(p, eps) for p in geom.geoms]).buffer(0)
    return geom


def clean_polygon(
    geom: BaseGeometry,
    fab_class: FabClass,
    *,
    simplify_factor: float = 1.0,
    fab_margin_mm: float = 0.0,
    keep_islands: bool = False,
    min_iou: float | None = None,
    preserve_corners: bool = False,
) -> tuple[BaseGeometry, dict[str, Any]]:
    """Repair, simplify and remove features below the fab minimum trace or gap.

    `simplify_factor` scales the simplification tolerance (the Student mesh logic raises it).
    `fab_margin_mm` adds extra clearance (e.g. 0.1 mm for wet-etch undercut on `lab`).
    `keep_islands` bridges disconnected islands with `min_trace` copper instead of dropping them.
    `min_iou` enforces a silhouette fidelity floor, raising `IMAGE_FIDELITY_LOW` if violated.
    `preserve_corners` skips destructive open/close and Douglas-Peucker simplification (collapsing
    only collinear points) for crisp Manhattan pixel grids and exact vector silhouettes.
    Returns the cleaned geometry (millimetres) and a report of what changed.
    """
    min_trace, min_gap = FAB_RULES[fab_class]
    eff_trace = min_trace + max(0.0, fab_margin_mm)
    eff_gap = min_gap + max(0.0, fab_margin_mm)
    report: dict[str, Any] = {
        "vertices_before": _vertex_count(geom),
        "effective_min_trace_mm": round(eff_trace, 4),
        "effective_min_gap_mm": round(eff_gap, 4),
        "preserve_corners": preserve_corners,
    }
    g = geom.buffer(0)
    tol = 0.0 if preserve_corners else min(min_trace, min_gap) / 4 * simplify_factor
    if preserve_corners:
        g = collapse_collinear(g)
    else:
        g = g.simplify(tol, preserve_topology=True)
        g = _morph_pass(g, eff_trace, eff_gap)
    if g.is_empty:
        raise AntennaError(
            f"outline vanishes after enforcing {eff_trace:g}/{eff_gap:g} mm ({fab_class.value}); "
            "make the outline larger, enable --auto-scale, or use a finer fabrication class",
            code=ExitCode.INVALID_INPUT,
            subcode="OUTLINE_TOO_FINE",
            details={
                "fab_class": fab_class.value,
                "min_trace_mm": min_trace,
                "min_gap_mm": min_gap,
                "effective_min_trace_mm": eff_trace,
                "effective_min_gap_mm": eff_gap,
            },
            hint="Increase the target board size / lower frequency, or pass --fab-class standard.",
        )
    if isinstance(g, MultiPolygon):
        if keep_islands:
            g, bridges_added = bridge_components(g, eff_trace)
            report["bridges_added"] = bridges_added
            report["pieces_dropped"] = 0
            if isinstance(g, MultiPolygon):
                parts = sorted(g.geoms, key=lambda p: p.area, reverse=True)
                report["pieces_dropped"] = len(parts) - 1
                g = parts[0]
        else:
            parts = sorted(g.geoms, key=lambda p: p.area, reverse=True)
            report["pieces_dropped"] = len(parts) - 1
            g = parts[0]
    # Drop sliver holes below the mesh-relevant minimum.
    min_hole = (2 * min_gap) ** 2
    if isinstance(g, Polygon) and g.interiors:
        holes = [r for r in g.interiors if Polygon(r).area >= min_hole]
        report["holes_dropped"] = len(g.interiors) - len(holes)
        g = Polygon(g.exterior, holes)
    # Run one confirmation morphological pass if residual sub-minimum features remain.
    if not preserve_corners:
        check_w = max(0.0, min_trace - 1e-4)
        check_g = max(0.0, min_gap - 1e-4)
        opened = g.buffer(-check_w / 2, join_style="mitre", mitre_limit=2.0).buffer(
            check_w / 2, join_style="mitre", mitre_limit=2.0
        )
        closed = g.buffer(check_g / 2, join_style="mitre", mitre_limit=2.0).buffer(
            -check_g / 2, join_style="mitre", mitre_limit=2.0
        )
        if float(g.difference(opened).area) > 0.02 or float(closed.difference(g).area) > 0.02:
            g2 = _morph_pass(g, eff_trace, eff_gap)
            if not g2.is_empty:
                if isinstance(g2, MultiPolygon):
                    g2 = max(g2.geoms, key=lambda p: p.area)
                g = g2
                report["second_pass"] = True
    g = unary_union(g)
    fidelity = polygon_fidelity(geom, g)
    report["vertices_after"] = _vertex_count(g)
    report["area_changed_pct"] = fidelity["area_changed_pct"]
    report["simplify_tolerance_mm"] = round(tol, 5)
    report["fidelity"] = fidelity
    if min_iou is not None and fidelity["iou"] < min_iou:
        suggested_scale = round(max(1.25, (min_iou / max(fidelity["iou"], 0.1)) ** 0.5), 2)
        raise AntennaError(
            f"cleaned outline IoU {fidelity['iou']:.3f} is below required {min_iou:.3f} "
            f"at {fab_class.value} ({min_trace:g}/{min_gap:g} mm)",
            code=ExitCode.INVALID_INPUT,
            subcode="IMAGE_FIDELITY_LOW",
            details={
                **fidelity,
                "min_iou": min_iou,
                "suggested_scale_factor": suggested_scale,
            },
            hint=f"Scale the outline up (~{suggested_scale}x), enable --auto-scale, or lower --min-iou.",
        )
    return g, report
