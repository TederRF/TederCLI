"""SAR phantom construction and peak extraction (C8)."""

from __future__ import annotations

from typing import Any

from ..sar_tissue import SOURCE, TISSUES


def add_phantom(hfss: Any, design: Any, log: Any) -> dict[str, Any]:
    """Create the tissue block below the board and enable SAR computation."""
    ph = design.phantom
    if ph is None:
        return {}
    tissue = TISSUES[ph.tissue]
    w, hb = design.board_mm
    margin = max(design.substrate.h_mm * 3, 5.0)
    mat = f"ACLI_TISSUE_{ph.tissue}"
    if not hfss.materials.exists_material(mat):
        m = hfss.materials.add_material(mat)
        m.permittivity = tissue["er"]
        m.conductivity = tissue["conductivity_s_m"]
    box = hfss.modeler.create_box(
        [-margin, -margin, -ph.distance_mm - ph.thickness_mm],
        [w + 2 * margin, hb + 2 * margin, ph.thickness_mm],
        name=f"Phantom_{ph.tissue}",
        material=mat,
    )
    hfss.sar_setup()
    log(f"phantom: {ph.tissue} at {ph.distance_mm} mm, {ph.input_power_w} W input")
    return {
        "tissue": ph.tissue,
        "distance_mm": ph.distance_mm,
        "thickness_mm": ph.thickness_mm,
        "input_power_w": ph.input_power_w,
        "source": SOURCE,
        "box": box.name,
    }


def extract_peak_sar(hfss: Any, design: Any, log: Any) -> dict[str, Any]:
    """Best-effort peak SAR read from HFSS's SAR solution."""
    out: dict[str, Any] = {}
    for expr in ("PeakSAR_1g", "PeakSAR_10g", "PeakSAR"):
        for category, context in (("SAR Fields", None), ("Fields", "SAR")):
            try:
                kwargs: dict[str, Any] = {
                    "expressions": [expr],
                    "setup_sweep_name": "Setup1 : LastAdaptive",
                    "report_category": category,
                }
                if context:
                    kwargs["context"] = context
                data = hfss.post.get_solution_data(**kwargs)
                if not data:
                    continue
                if hasattr(data, "get_expression_data"):
                    _, raw = data.get_expression_data(expression=expr, formula="real")
                else:
                    raw = data.data_real(expr)
                values = [float(v) for v in raw if v is not None]
                if values:
                    key = (
                        "peak_sar_1g_w_kg"
                        if "1g" in expr
                        else ("peak_sar_10g_w_kg" if "10g" in expr else "peak_sar_w_kg")
                    )
                    out[key] = max(values)
                    break
            except Exception as exc:  # noqa: BLE001 - SAR reporting varies by AEDT release
                log(f"SAR read via {category}/{expr} failed: {type(exc).__name__}")
                continue
        if out:
            break
    if not out:
        log("SAR values could not be read from this AEDT release")
    out["input_power_w"] = design.phantom.input_power_w
    return out
