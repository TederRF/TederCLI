"""Fabrication-class design rule checks."""

from __future__ import annotations

from typing import Any

from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry

from .errors import AntennaError, ExitCode
from .geometry import from_models, rect
from .schemas import FAB_RULES, Design

# Area (mm^2) of sub-minimum features tolerated before a violation is raised. It absorbs
# numeric noise from the buffer operations, not real undersized features.
AREA_TOLERANCE_MM2 = 0.02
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


def _thin_area(g: BaseGeometry, min_width: float) -> float:
    min_width -= FEATURE_EPS_MM
    opened = g.buffer(-min_width / 2, join_style="mitre", mitre_limit=2.0).buffer(
        min_width / 2, join_style="mitre", mitre_limit=2.0
    )
    return float(g.difference(opened).area)


def _gap_area(g: BaseGeometry, min_gap: float) -> float:
    min_gap -= FEATURE_EPS_MM
    closed = g.buffer(min_gap / 2, join_style="mitre", mitre_limit=2.0).buffer(
        -min_gap / 2, join_style="mitre", mitre_limit=2.0
    )
    return float(closed.difference(g).area)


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
        thin = _thin_area(g, min_trace)
        gap = _gap_area(g, min_gap)
        metrics[f"{layer}_thin_feature_area_mm2"] = round(thin, 5)
        metrics[f"{layer}_narrow_gap_area_mm2"] = round(gap, 5)
        if thin > AREA_TOLERANCE_MM2:
            violations.append(
                f"{layer} copper has features narrower than {min_trace} mm ({thin:.3f} mm^2)"
            )
        if gap > AREA_TOLERANCE_MM2:
            violations.append(
                f"{layer} copper has gaps narrower than {min_gap} mm ({gap:.3f} mm^2)"
            )
        if layer == "top" and _components(g) != 1:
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
    metrics["vias"] = len(design.vias)
    metrics["violations"] = violations
    metrics["ok"] = not violations
    return metrics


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
