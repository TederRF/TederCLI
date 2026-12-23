"""Unit tests for ImageRadiator, fidelity reporting, island bridging, and DRC spatial map."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.ops import unary_union

from antenna_cli import drc, service
from antenna_cli.errors import AntennaError
from antenna_cli.families.image_based import ImageRadiator, _feed_anchor_x
from antenna_cli.geometry import from_models
from antenna_cli.image import bridge_components, clean_polygon, polygon_fidelity, trace
from antenna_cli.kb import get_substrate
from antenna_cli.mesh import fit_to_budget
from antenna_cli.profile import STUDENT
from antenna_cli.schemas import FabClass, Spec


def _make_two_leg_silhouette() -> Polygon:
    """U-shaped / two-leg silhouette where naive mean-x lands in the empty gap."""
    left = box(0.0, 0.0, 4.0, 12.0)
    right = box(10.0, 0.0, 14.0, 12.0)
    top = box(0.0, 8.0, 14.0, 14.0)
    return unary_union([left, right, top])  # type: ignore[return-value]


def _make_png(path: Path, *, dark_bg: bool = False) -> Path:
    bg = 20 if dark_bg else 245
    fg = 240 if dark_bg else 15
    im = Image.new("L", (160, 160), color=bg)
    draw = ImageDraw.Draw(im)
    draw.rectangle([30, 30, 130, 130], fill=fg)
    draw.rectangle([60, 60, 100, 100], fill=bg)
    im.save(path)
    return path


def test_feed_anchor_avoids_gap_between_legs() -> None:
    poly = _make_two_leg_silhouette()
    fx, ay = _feed_anchor_x(poly, feed_w=2.0, offset=0.0)
    # Must land on either left leg [0, 4] or right leg [10, 14], never in the gap (4, 10).
    assert (0.0 <= fx <= 4.0) or (10.0 <= fx <= 14.0)
    assert ay >= 0.0


def test_image_radiator_lab_drc_and_no_rotation() -> None:
    spec = Spec(freq_ghz=2.45, substrate="fr4", fab_class=FabClass.LAB)
    sub = get_substrate("fr4").to_substrate()
    fam = ImageRadiator()
    outline = box(0.0, 0.0, 10.0, 20.0)  # tall silhouette
    d = fam.build(spec, sub, outline=outline, ground_mode="partial")
    assert d.family == "image-radiator"
    assert d.params["rotated"] is False
    assert d.params["ground_mode"] == "partial"
    assert "iou" in d.params["fidelity"]
    check = drc.require_valid(d)
    assert check["ok"] is True
    top = from_models(d.layers["top"])
    assert not isinstance(top, MultiPolygon)


def test_image_radiator_full_ground_and_rebuild_roundtrip() -> None:
    spec = Spec(freq_ghz=2.45, substrate="fr4", fab_class=FabClass.LAB)
    sub = get_substrate("fr4").to_substrate()
    fam = ImageRadiator()
    d = fam.build(spec, sub, outline=_make_two_leg_silhouette(), ground_mode="full", offset=0.25)
    assert d.params["ground_mode"] == "full"
    d2 = fam.rebuild_params(d, {"scale": 1.1, "match": 1.2, "offset": -0.3})
    assert d2.params["scale"] == 1.1
    assert d2.params["match"] == 1.2
    assert d2.params["feed_offset"] == -0.3
    assert d2.params["ground_mode"] == "full"
    drc.require_valid(d2)


def test_bridge_components_connects_islands() -> None:
    mp = MultiPolygon([box(0, 0, 6, 6), box(10, 0, 16, 6), box(5, 10, 11, 16)])
    merged, count = bridge_components(mp, bridge_width_mm=1.2)
    assert count == 2
    assert not isinstance(merged, MultiPolygon)
    assert merged.area > mp.area


def test_clean_polygon_fidelity_and_min_iou_error() -> None:
    raw = unary_union([box(0, 0, 20, 20), box(20, 9.8, 30, 10.2)])  # thin 0.4 mm tail
    cleaned, rep = clean_polygon(raw, FabClass.LAB)
    assert rep["fidelity"]["iou"] < 1.0
    assert rep["fidelity"]["area_changed_pct"] >= 0.0
    # Extreme comb that loses massive area at lab 1.0 mm
    comb = unary_union([box(0, 0, 20, 2), *[box(i * 1.4, 2, i * 1.4 + 0.6, 18) for i in range(14)]])
    with pytest.raises(AntennaError) as exc:
        clean_polygon(comb, FabClass.LAB, min_iou=0.95)
    assert exc.value.subcode == "IMAGE_FIDELITY_LOW"
    assert "suggested_scale_factor" in exc.value.details


def test_trace_flags_and_missing_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    png = _make_png(tmp_path / "dark.png", dark_bg=True)
    res = trace(png, bg="dark", threshold=120)
    assert res.report["mask_source"] == "manual"
    assert res.report["background"] == "dark"
    res_inv = trace(png, invert=True)
    assert res_inv.report["inverted"] is True
    monkeypatch.setitem(__import__("sys").modules, "onnxruntime", None)
    with pytest.raises(AntennaError) as exc:
        trace(png, backend="onnx")
    assert exc.value.subcode == "MISSING_DEPENDENCY"


def test_polygon_fidelity_handles_identical_and_drc_map() -> None:
    p = box(0, 0, 10, 10)
    fid = polygon_fidelity(p, p)
    assert fid["iou"] == 1.0
    assert fid["hausdorff_mm"] == 0.0
    spec = Spec(freq_ghz=2.45, substrate="fr4", fab_class=FabClass.LAB)
    sub = get_substrate("fr4").to_substrate()
    d = ImageRadiator().build(spec, sub, outline=p)
    diag = drc.diagnose_design(d)
    assert diag["ok"] is True
    assert "regions" in diag
    assert "top" in diag["regions"]


def test_fit_to_budget_preserves_image_radiator_extras() -> None:
    spec = Spec(freq_ghz=2.45, substrate="fr4", fab_class=FabClass.LAB)
    sub = get_substrate("fr4").to_substrate()
    d = ImageRadiator().build(
        spec, sub, outline=box(0, 0, 12, 12), ground_mode="full", offset=0.3
    )
    fitted, est, _ = fit_to_budget(d, STUDENT)
    assert est.within_budget
    assert fitted.params["ground_mode"] == "full"
    assert fitted.params["feed_offset"] == pytest.approx(0.3)


def test_service_image_trace_returns_fidelity_and_drc_map(tmp_path: Path) -> None:
    png = _make_png(tmp_path / "logo.png")
    out_json = tmp_path / "outline.json"
    tr = service.image_trace(png, role="radiator", fab_class="lab", out=out_json)
    assert "fidelity" in tr
    assert out_json.is_file()
    spec = Spec(freq_ghz=2.45, substrate="fr4", fab_class=FabClass.LAB)
    design_out = tmp_path / "design.json"
    dn = service.design_new(spec, image=out_json, family="image-radiator", out=design_out)
    assert dn["family"] == "image-radiator"
    dm = service.design_drc_map(design_out)
    assert dm["ok"] is True
    assert "regions" in dm
    assert np.isfinite(float(dn["board_mm"][0]))
