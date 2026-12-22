"""Import Gerber/DXF copper back into the Design schema (C9).

Our own fab export writes `design.json` next to the Gerbers, so that round trip is exact.
For a third-party Gerber folder, dark Regions are copper and clear Regions are holes;
the board outline comes from the Edge_Cuts layer, and the feed is placed where the top
copper reaches the bottom board edge.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from .. import kb
from ..design import load_design
from ..drc import require_valid
from ..errors import invalid
from ..geometry import to_models
from ..schemas import Design, Port, Spec


def _require_gerbonara() -> None:
    try:
        import gerbonara  # noqa: F401
    except ImportError as exc:
        raise invalid(
            "Gerber import needs gerbonara: pip install antenna-cli[fab]",
            "MISSING_DEPENDENCY",
        ) from exc


def _polygons_from_gerber(path: Path) -> list[Polygon]:
    from gerbonara import GerberFile
    from gerbonara.graphic_objects import Region

    gf = GerberFile.open(path)
    dark: list[Polygon] = []
    clear: list[Polygon] = []
    for obj in gf.objects:
        if not isinstance(obj, Region):
            continue
        pts = [(float(x), float(y)) for x, y in obj.outline]
        if len(pts) < 3:
            continue
        poly = Polygon(pts)
        if not poly.is_valid:
            poly = poly.buffer(0)
        (dark if obj.polarity_dark else clear).append(poly)
    if not dark:
        return []
    geom = unary_union(dark)
    for hole in clear:
        geom = geom.difference(hole)
    return [p for p in (geom.geoms if hasattr(geom, "geoms") else [geom]) if not p.is_empty]


def _outline_bounds(directory: Path) -> tuple[float, float] | None:
    from gerbonara import GerberFile
    from gerbonara.graphic_objects import Line

    for path in sorted(directory.glob("*Edge_Cuts*")):
        gf = GerberFile.open(path)
        pts = []
        for obj in gf.objects:
            if isinstance(obj, Line):
                pts.extend([(obj.x1, obj.y1), (obj.x2, obj.y2)])
            elif hasattr(obj, "outline"):
                pts.extend((float(x), float(y)) for x, y in obj.outline)
        if pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            return max(xs) - min(xs), max(ys) - min(ys)
    return None


def _feed_guess(top: Any, board_w: float) -> tuple[float, float]:
    """Where the top copper reaches the bottom edge, else the board centre."""
    if top is None or top.is_empty:
        return board_w / 2, 3.0
    edge = top.intersection(LineString([(0, 0), (board_w, 0)]))
    if edge.is_empty:
        return board_w / 2, 3.0
    xs = [c[0] for geom in (edge.geoms if hasattr(edge, "geoms") else [edge]) for c in geom.coords]
    if not xs:
        return board_w / 2, 3.0
    return (min(xs) + max(xs)) / 2, max(0.5, max(xs) - min(xs))


def import_gerber(
    directory: Path,
    *,
    substrate_id: str = "fr4",
    freq_ghz: float = 2.45,
    name: str | None = None,
) -> Design:
    """Build a Design from a fab folder, preferring its own `design.json` when present."""
    directory = Path(directory)
    if not directory.is_dir():
        raise invalid(f"{directory} is not a folder", "NOT_A_DIRECTORY")
    own = directory / "design.json"
    if own.is_file():
        return load_design(own)
    _require_gerbonara()
    files = {suffix: list(directory.glob(f"*{suffix}")) for suffix in (".gtl", ".gbl")}
    if not files[".gtl"] or not files[".gbl"]:
        raise invalid("need .gtl and .gbl copper layers", "GERBER_LAYERS_MISSING")
    top_polys = _polygons_from_gerber(files[".gtl"][0])
    bottom_polys = _polygons_from_gerber(files[".gbl"][0])
    board = _outline_bounds(directory)
    if board is None:
        raise invalid("need an Edge_Cuts outline or design.json", "GERBER_OUTLINE_MISSING")
    top = unary_union(top_polys) if top_polys else None
    bottom = unary_union(bottom_polys) if bottom_polys else None
    if top is None or top.is_empty:
        raise invalid("top copper is empty", "GERBER_EMPTY")
    fx, fw = _feed_guess(top, board[0])
    sub = kb.get_substrate(substrate_id).to_substrate()
    design = Design(
        name=name or directory.name,
        family="imported",
        substrate=sub,
        board_mm=board,
        layers={"top": to_models(top), "bottom": to_models(bottom)},
        port=Port(x_mm=fx, y_mm=0.0, width_mm=fw),
        spec=Spec(freq_ghz=freq_ghz, substrate=substrate_id),
        notes=[f"imported from {directory}; feed position estimated from top copper"],
    )
    require_valid(design)
    return design


def export_model(design: Design, out: Path, fmt: str = "step") -> dict[str, Any]:
    """Export a design's HFSS model. Filled by the engine; see HfssSolver.export_model."""
    from ..engine.hfss import HfssSolver

    return HfssSolver().export_model(design, out, fmt)
