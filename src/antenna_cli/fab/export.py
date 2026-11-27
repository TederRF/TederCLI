"""Fabrication export: Gerber, DXF, BOM and notes. Requires the `fab` extra."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from shapely.geometry import Polygon

from ..errors import AntennaError, ExitCode, invalid
from ..geometry import from_models
from ..schemas import FAB_RULES, Design, Verdict

GERBER_LAYERS = {
    "top": ("F_Cu", ".gtl"),
    "bottom": ("B_Cu", ".gbl"),
}
OUTLINE_LINE_WIDTH_MM = 0.1
READBACK_TOLERANCE = 0.002  # 0.2 % of copper area


def _require(module: str) -> Any:
    try:
        return __import__(module)
    except ImportError as exc:
        raise AntennaError(
            f"fabrication export needs {module}: pip install antenna-cli[fab]",
            code=ExitCode.INVALID_INPUT,
            subcode="MISSING_DEPENDENCY",
        ) from exc


def _polygons(geom: Any) -> list[Polygon]:
    if geom.is_empty:
        return []
    return list(geom.geoms) if hasattr(geom, "geoms") else [geom]


def write_gerber_layer(path: Path, geom: Any) -> None:
    _require("gerbonara")
    from gerbonara import GerberFile
    from gerbonara.graphic_objects import Region
    from gerbonara.utils import MM

    gf = GerberFile()
    for poly in _polygons(geom):
        ext = [(float(x), float(y)) for x, y in poly.exterior.coords]
        gf.objects.append(Region(outline=ext, unit=MM, polarity_dark=True))
        for hole in poly.interiors:
            gf.objects.append(
                Region(
                    outline=[(float(x), float(y)) for x, y in hole.coords],
                    unit=MM,
                    polarity_dark=False,
                )
            )
    gf.save(path)


def write_outline_layer(path: Path, board: tuple[float, float]) -> None:
    _require("gerbonara")
    from gerbonara import GerberFile
    from gerbonara.apertures import CircleAperture
    from gerbonara.graphic_objects import Line
    from gerbonara.utils import MM

    ap = CircleAperture(OUTLINE_LINE_WIDTH_MM, unit=MM)
    w, h = board
    pts = [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h), (0.0, 0.0)]
    gf = GerberFile()
    for (x1, y1), (x2, y2) in zip(pts[:-1], pts[1:], strict=True):
        gf.objects.append(Line(x1, y1, x2, y2, aperture=ap, unit=MM))
    gf.save(path)


def read_back_area(path: Path) -> float:
    """Area (mm^2) of copper in a Gerber file written by `write_gerber_layer`."""
    _require("gerbonara")
    from gerbonara import GerberFile
    from gerbonara.graphic_objects import Region

    gf = GerberFile.open(path)
    area = 0.0
    for obj in gf.objects:
        if isinstance(obj, Region):
            pts = [(x, y) for x, y in obj.outline]
            a = abs(Polygon(pts).area) if len(pts) >= 3 else 0.0
            area += a if obj.polarity_dark else -a
    return area


def write_drill(path: Path, design: Design) -> None:
    """Excellon drill file for plated vias."""
    _require("gerbonara")
    from gerbonara import ExcellonFile
    from gerbonara.apertures import ExcellonTool
    from gerbonara.graphic_objects import Flash
    from gerbonara.utils import MM

    f = ExcellonFile()
    tools: dict[float, Any] = {}
    for via in design.vias:
        tool = tools.setdefault(via.drill_mm, ExcellonTool(via.drill_mm, plated=True, unit=MM))
        f.objects.append(Flash(via.x_mm, via.y_mm, tool, unit=MM))
    f.save(path)


def write_dxf(path: Path, design: Design) -> None:
    _require("ezdxf")
    from ezdxf import units
    from ezdxf.filemanagement import new as new_dxf

    doc = new_dxf("R2010")
    doc.units = units.MM
    for name, color in (("TOP_COPPER", 1), ("BOTTOM_COPPER", 5), ("OUTLINE", 7)):
        doc.layers.add(name, color=color)
    msp = doc.modelspace()
    for layer, dxf_layer in (("top", "TOP_COPPER"), ("bottom", "BOTTOM_COPPER")):
        for poly in _polygons(from_models(design.layers.get(layer, []))):
            msp.add_lwpolyline(
                list(poly.exterior.coords)[:-1], close=True, dxfattribs={"layer": dxf_layer}
            )
            for hole in poly.interiors:
                msp.add_lwpolyline(
                    list(hole.coords)[:-1], close=True, dxfattribs={"layer": dxf_layer}
                )
    w, h = design.board_mm
    msp.add_lwpolyline(
        [(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": "OUTLINE"}
    )
    doc.saveas(path)


def write_bom(path: Path, design: Design) -> None:
    sub = design.substrate
    min_trace, min_gap = FAB_RULES[design.spec.fab_class]
    rows: list[list[Any]] = [
        ["item", "description", "quantity", "notes"],
        [
            "PCB",
            f"{sub.name}, {sub.h_mm} mm core, 1 oz ({sub.cu_t_mm * 1000:.0f} um) copper both sides, "
            f"{design.board_mm[0]:.2f} x {design.board_mm[1]:.2f} mm",
            1,
            f"er={sub.er}, tan_d={sub.tand}; source: {sub.source or 'n/a'}",
        ],
        [
            "Connector",
            "Edge-launch SMA jack, 50 ohm, for the board thickness above",
            1,
            "Choose a part whose datasheet lists this thickness; verify the footprint and "
            "re-tune if the connector shifts resonance",
        ],
        ["Process", f"{design.spec.fab_class.value} class: min trace/gap {min_trace} mm", "", ""],
    ]
    with path.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)


def write_notes(
    path: Path, design: Design, verdict: Verdict, run_id: str, warnings: list[str]
) -> None:
    from ..synth import equations as eq

    sub = design.substrate
    min_trace, min_gap = FAB_RULES[design.spec.fab_class]
    feed_w = design.port.width_mm
    banner = ""
    if warnings:
        banner = "> **WARNING**\n" + "".join(f"> - {w}\n" for w in warnings) + "\n"
    lines = [
        f"# Fabrication notes: {design.name}",
        "",
        banner,
        f"Run: `{run_id}`. Family: `{design.family}`. Target: {design.spec.freq_ghz} GHz.",
        "",
        "## Board",
        f"- Size: {design.board_mm[0]:.3f} x {design.board_mm[1]:.3f} mm (outline layer `Edge_Cuts`).",
        f"- Laminate: {sub.name}, {sub.h_mm} mm, er {sub.er}, tan d {sub.tand}. Source: {sub.source or 'n/a'}.",
        f"- Copper: {sub.cu_t_mm * 1000:.0f} um (1 oz) on both sides.",
        (
            f"- Plated vias: {len(design.vias)} (see the .drl file), drill "
            + ", ".join(sorted({f"{v.drill_mm:g} mm" for v in design.vias}))
            + ". The SMA is an edge-launch part."
            if design.vias
            else "- No drilled holes. The SMA is an edge-launch part."
        ),
        "",
        "## Rules",
        f"- Fabrication class: {design.spec.fab_class.value} (min trace {min_trace} mm, min gap {min_gap} mm).",
        f"- Feed: 50 ohm microstrip, width {feed_w:.3f} mm (static Z0 = "
        f"{eq.microstrip_z0(sub.er, feed_w, sub.h_mm):.1f} ohm). Ask the fabricator to hold the width "
        "and the dielectric thickness; both move the impedance and the resonance.",
        "- Do not apply solder mask over the radiator unless it was part of the simulation.",
        "- Copper finish: a flat finish such as ENIG is preferred over HASL for RF boards.",
        "",
        "## Verification status",
        f"- Engine: {verdict.engine} ({'electromagnetic solver' if verdict.simulated else 'TEST DOUBLE, NOT A SIMULATION'}).",
        f"- Verdict: {'PASS' if verdict.passed else 'FAIL'}.",
        *[
            f"- {c.name}: {'ok' if c.passed else 'FAILED'}; achieved {c.achieved}; required {c.required}"
            for c in verdict.checks
        ],
        "",
        "## Not covered",
        "- Fabrication tolerance sensitivity (er, thickness, etching) is not analyzed in this version.",
        "- The SMA connector is not modelled; measured resonance can sit lower than simulated.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def export_fab(
    design: Design,
    verdict: Verdict,
    run_id: str,
    out_dir: Path,
    *,
    allow_unsimulated: bool = False,
    allow_failing: bool = False,
) -> dict[str, Any]:
    """Write the manufacturer package. Refuses unsimulated or failing designs unless allowed."""
    warnings: list[str] = []
    if not verdict.simulated:
        if not allow_unsimulated:
            raise invalid(
                "this run came from the fake engine and is not a simulation; "
                "re-run with --engine hfss or pass --allow-unsimulated",
                "NOT_SIMULATED",
            )
        warnings.append("results come from a test double, not an electromagnetic solver")
    if not verdict.passed:
        if not allow_failing:
            raise invalid(
                "the design did not meet its specification; pass --allow-failing to export anyway",
                "SPEC_NOT_MET",
            )
        warnings.append("the design did NOT meet its specification")
    _require("gerbonara")
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = design.name
    written: list[str] = []
    checks: dict[str, Any] = {}
    for layer, (tag, ext) in GERBER_LAYERS.items():
        geom = from_models(design.layers.get(layer, []))
        path = out_dir / f"{stem}-{tag}{ext}"
        write_gerber_layer(path, geom)
        written.append(path.name)
        src = float(geom.area)
        back = read_back_area(path)
        rel = abs(back - src) / src if src else 0.0
        checks[layer] = {
            "source_area_mm2": round(src, 4),
            "readback_area_mm2": round(back, 4),
            "relative_error": rel,
        }
        if rel > READBACK_TOLERANCE:
            raise AntennaError(
                f"Gerber read-back area differs by {rel * 100:.2f} % on {layer} copper",
                code=ExitCode.SOLVER_ERROR,
                subcode="GERBER_READBACK_MISMATCH",
                details=checks,
            )
    outline = out_dir / f"{stem}-Edge_Cuts.gko"
    write_outline_layer(outline, design.board_mm)
    written.append(outline.name)
    if design.vias:
        drill = out_dir / f"{stem}-PTH.drl"
        write_drill(drill, design)
        written.append(drill.name)
    dxf = out_dir / f"{stem}.dxf"
    write_dxf(dxf, design)
    bom = out_dir / "bom.csv"
    write_bom(bom, design)
    notes = out_dir / "FABRICATION_NOTES.md"
    write_notes(notes, design, verdict, run_id, warnings)
    written += [dxf.name, bom.name, notes.name]
    (out_dir / "design.json").write_text(design.model_dump_json(indent=2), encoding="utf-8")
    (out_dir / "verdict.json").write_text(verdict.model_dump_json(indent=2), encoding="utf-8")
    written += ["design.json", "verdict.json"]
    manifest = {"run": run_id, "files": written, "readback": checks, "warnings": warnings}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
