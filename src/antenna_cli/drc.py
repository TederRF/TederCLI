"""Fabrication-class design rule checks."""

from __future__ import annotations

from typing import Any

from shapely.affinity import scale as affine_scale
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry

from .errors import AntennaError, ExitCode
from .geometry import from_models, rect
from .schemas import FAB_RULES, Design, LumpedElement

# Area (mm^2) of sub-minimum features tolerated before a violation is raised. It absorbs
# numeric noise from the buffer operations, not real undersized features.
AREA_TOLERANCE_MM2 = 0.02
# Isolated GEOS mitre-limit corner slivers below this area (mm^2) are ignored per region so
# dense multi-hole polygons (300+ holes) do not accumulate noise into a false violation.
MIN_FEATURE_SLIVER_MM2 = 0.002
MIN_DRILL_MM = 0.3
ANNULAR_RING_MM = 0.15
EDGE_TOLERANCE_MM = 1e-6
# A feature exactly at the minimum is legal. The morphological test uses a width this much
# smaller so floating-point noise cannot flag a feature that is exactly min_width / min_gap.
FEATURE_EPS_MM = 1e-4


def _components(g: BaseGeometry) -> int:
    if g.is_empty:
        return 0
    return len(g.geoms) if isinstance(g, MultiPolygon) else 1


# Dense multi-hole polygons (>20 regions) report worst single region to absorb mitre noise;
# simpler polygons sum all significant regions so distributed thin traces cannot hide.
DENSE_REGION_THRESHOLD = 20


def _significant_areas(diff: BaseGeometry) -> list[float]:
    if diff.is_empty:
        return []
    if isinstance(diff, Polygon):
        return [float(diff.area)] if diff.area >= MIN_FEATURE_SLIVER_MM2 else []
    geoms = getattr(diff, "geoms", ())
    return [
        float(g.area) for g in geoms if isinstance(g, Polygon) and g.area >= MIN_FEATURE_SLIVER_MM2
    ]


def _significant_area(diff: BaseGeometry) -> float:
    areas = _significant_areas(diff)
    if not areas:
        return 0.0
    if len(areas) <= DENSE_REGION_THRESHOLD:
        return float(sum(areas))
    return float(max(areas))


def _thin_metrics(g: BaseGeometry, min_width: float) -> tuple[float, int]:
    min_width -= FEATURE_EPS_MM
    opened = g.buffer(-min_width / 2, join_style="mitre", mitre_limit=2.0).buffer(
        min_width / 2, join_style="mitre", mitre_limit=2.0
    )
    areas = _significant_areas(g.difference(opened))
    if not areas:
        return 0.0, 0
    total = sum(areas) if len(areas) <= DENSE_REGION_THRESHOLD else max(areas)
    return float(total), len(areas)


def _gap_metrics(g: BaseGeometry, min_gap: float) -> tuple[float, int]:
    min_gap -= FEATURE_EPS_MM
    closed = g.buffer(min_gap / 2, join_style="mitre", mitre_limit=2.0).buffer(
        -min_gap / 2, join_style="mitre", mitre_limit=2.0
    )
    areas = _significant_areas(closed.difference(g))
    if not areas:
        return 0.0, 0
    total = sum(areas) if len(areas) <= DENSE_REGION_THRESHOLD else max(areas)
    return float(total), len(areas)


def _thin_area(g: BaseGeometry, min_width: float) -> float:
    return _thin_metrics(g, min_width)[0]


def _gap_area(g: BaseGeometry, min_gap: float) -> float:
    return _gap_metrics(g, min_gap)[0]


def check_design(design: Design) -> dict[str, Any]:
    """Return metrics and a list of violations. Never raises for rule failures."""
    min_trace, min_gap = FAB_RULES[design.spec.fab_class]
    board = rect(0.0, 0.0, *design.board_mm)
    violations: list[str] = []
    metrics: dict[str, Any] = {
        "fab_class": design.spec.fab_class.value,
        "min_trace_mm": min_trace,
        "min_gap_mm": min_gap,
        "board_mm": list(design.board_mm),
    }
    for layer in ("top", "bottom"):
        g = from_models(design.layers.get(layer, []))
        if g.is_empty:
            if layer == "top":
                violations.append("top copper is empty")
            continue
        if not g.is_valid:
            violations.append(f"{layer} copper has invalid geometry (self-intersection)")
            continue
        outside = g.difference(board.buffer(EDGE_TOLERANCE_MM))
        if outside.area > 1e-9:
            violations.append(f"{layer} copper extends {outside.area:.3f} mm^2 beyond the board")
        thin, thin_count = _thin_metrics(g, min_trace)
        gap, gap_count = _gap_metrics(g, min_gap)
        metrics[f"{layer}_thin_feature_area_mm2"] = round(thin, 5)
        metrics[f"{layer}_narrow_gap_area_mm2"] = round(gap, 5)
        metrics[f"{layer}_thin_region_count"] = thin_count
        metrics[f"{layer}_narrow_gap_count"] = gap_count
        if thin > AREA_TOLERANCE_MM2:
            violations.append(
                f"{layer} copper has features narrower than {min_trace} mm ({thin:.3f} mm^2)"
            )
        if gap > AREA_TOLERANCE_MM2:
            violations.append(
                f"{layer} copper has gaps narrower than {min_gap} mm ({gap:.3f} mm^2)"
            )
        if (
            layer == "top"
            and _components(g) != 1
            and not design.lumped
            and len(design.all_ports()) == 1
        ):
            violations.append(f"top copper has {_components(g)} separate pieces; expected 1")
        if layer == "bottom":
            metrics["bottom_pieces"] = _components(g)
        metrics[f"{layer}_area_mm2"] = round(g.area, 4)
    px, w = design.port.x_mm, design.port.width_mm
    top = from_models(design.layers.get("top", []))
    if not top.is_empty:
        port_line = rect(px - w / 2, 0.0, px + w / 2, 0.05)
        if (
            not top.contains(port_line.buffer(-1e-6))
            and top.intersection(port_line).area < 0.9 * port_line.area
        ):
            violations.append("feed line does not reach the port at the board edge")
    bottom = from_models(design.layers.get("bottom", []))
    for k, via in enumerate(design.vias):
        if via.drill_mm < MIN_DRILL_MM:
            violations.append(f"via {k} drill {via.drill_mm} mm is below {MIN_DRILL_MM} mm")
        # The drill plus an annular ring must sit inside copper on both layers.
        pad = Point(via.x_mm, via.y_mm).buffer(via.drill_mm / 2 + ANNULAR_RING_MM)
        for name, layer in (("top", top), ("bottom", bottom)):
            if layer.is_empty or layer.intersection(pad).area < 0.98 * pad.area:
                violations.append(
                    f"via {k} at ({via.x_mm:.2f}, {via.y_mm:.2f}) is not fully on {name} copper"
                )
    violations.extend(_check_v2_features(design))
    metrics["vias"] = len(design.vias)
    metrics["violations"] = violations
    metrics["ok"] = not violations
    return metrics


def _region_summaries(diff: BaseGeometry, limit: int = 20) -> list[dict[str, Any]]:
    if diff.is_empty:
        return []
    parts = [diff] if isinstance(diff, Polygon) else list(getattr(diff, "geoms", ()))
    parts = [p for p in parts if isinstance(p, Polygon) and p.area >= MIN_FEATURE_SLIVER_MM2]
    parts.sort(key=lambda p: p.area, reverse=True)
    out: list[dict[str, Any]] = []
    for p in parts[:limit]:
        b = p.bounds
        c = p.centroid
        out.append(
            {
                "area_mm2": round(float(p.area), 4),
                "bbox_mm": [round(float(v), 3) for v in b],
                "centroid_mm": [round(float(c.x), 3), round(float(c.y), 3)],
            }
        )
    return out


def diagnose_design(design: Design) -> dict[str, Any]:
    """Run DRC plus spatial bounding-box maps for thin features and narrow gaps."""
    result = check_design(design)
    min_trace, min_gap = FAB_RULES[design.spec.fab_class]
    tw = max(0.0, min_trace - FEATURE_EPS_MM)
    gw = max(0.0, min_gap - FEATURE_EPS_MM)
    regions: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for layer in ("top", "bottom"):
        g = from_models(design.layers.get(layer, []))
        if g.is_empty or not g.is_valid:
            continue
        opened = g.buffer(-tw / 2, join_style="mitre", mitre_limit=2.0).buffer(
            tw / 2, join_style="mitre", mitre_limit=2.0
        )
        closed = g.buffer(gw / 2, join_style="mitre", mitre_limit=2.0).buffer(
            -gw / 2, join_style="mitre", mitre_limit=2.0
        )
        regions[layer] = {
            "thin_features": _region_summaries(g.difference(opened)),
            "narrow_gaps": _region_summaries(closed.difference(g)),
        }
    return {**result, "regions": regions}


def require_valid(design: Design) -> dict[str, Any]:
    """Run the checks and raise exit code 3 when any rule is violated."""
    result = check_design(design)
    if result["violations"]:
        raise AntennaError(
            "design violates fabrication rules: " + "; ".join(result["violations"]),
            code=ExitCode.DRC_VIOLATION,
            subcode="DRC_VIOLATION",
            details=result,
        )
    return result


def polygon_of(design: Design, layer: str) -> Polygon | MultiPolygon:
    g = from_models(design.layers.get(layer, []))
    return g


def _check_v2_features(design: Design) -> list[str]:
    """Checks for v2 ports, lumped elements and symmetry (v1 designs return no extra issues)."""
    out: list[str] = []
    w, h = design.board_mm
    board = rect(0.0, 0.0, w, h)
    top = from_models(design.layers.get("top", []))
    bottom = from_models(design.layers.get("bottom", []))
    ports = design.all_ports()
    for k, port in enumerate(ports):
        tag = f"port {port.name or k + 1}"
        if not (0 < port.x_mm < w and 0 <= port.y_mm <= h):
            out.append(f"{tag} at ({port.x_mm:.2f}, {port.y_mm:.2f}) is outside the board")
        if port.width_mm <= 0:
            out.append(f"{tag} width must be positive")
        if port.kind == "wave":
            if not port.height_mm:
                out.append(f"{tag} wave port has no sheet height")
            else:
                if not (port.x_mm - port.width_mm / 2 >= 0 and port.x_mm + port.width_mm / 2 <= w):
                    out.append(f"{tag} wave-port sheet leaves the board")
                ref = bottom if port.reference == "bottom" else top
                if ref.is_empty or not top.intersection(ref).area:
                    out.append(f"{tag} has no signal/reference copper")
        if port.kind == "floquet" and not design.boundary.lattice:
            out.append(f"{tag} Floquet port needs a lattice-pair boundary")
    for el in design.lumped:
        out.extend(_check_lumped(el, board, top, bottom))
    if design.boundary.symmetry != "none":
        out.extend(_symmetry_violations(design, top, bottom))
    return out


def _check_lumped(
    el: LumpedElement, board: BaseGeometry, top: BaseGeometry, bottom: BaseGeometry
) -> list[str]:
    out: list[str] = []
    g = from_models([el.polygon])
    if g.is_empty or not g.is_valid:
        return [f"lumped {el.name} has an empty or invalid polygon"]
    if not board.contains(g):
        out.append(f"lumped {el.name} is outside the board")
    if el.kind == "impedance" and el.impedance_ohm_sq <= 0:
        out.append(f"lumped {el.name} impedance sheet needs a positive ohms/square value")
    if el.kind == "rlc" and not (el.r_ohm or el.l_nh or el.c_pf or el.states):
        out.append(f"lumped {el.name} has no R, L or C value")
    for state, values in el.states.items():
        unknown = set(values) - {"r_ohm", "l_nh", "c_pf", "impedance_ohm_sq"}
        if unknown:
            out.append(f"lumped {el.name} state {state} has unknown fields {sorted(unknown)}")
    return out


def _symmetry_violations(design: Design, top: BaseGeometry, bottom: BaseGeometry) -> list[str]:
    """Mirror about the primary port's x; a symmetry plane is only valid if the copper is."""
    cx = design.port.x_mm
    out: list[str] = []
    for name, layer in (("top", top), ("bottom", bottom)):
        if layer.is_empty:
            continue
        mirror = affine_scale(layer, xfact=-1.0, yfact=1.0, origin=(cx, 0))
        diff = layer.symmetric_difference(mirror).area
        if diff > 0.001 * max(layer.area, 1e-9):
            out.append(
                f"{name} copper is not symmetric about x={cx:.3f} mm "
                f"({diff:.3f} mm^2 mismatch); symmetry={design.boundary.symmetry} is invalid"
            )
    return out
