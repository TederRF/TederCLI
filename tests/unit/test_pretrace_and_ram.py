"""Unit tests for Phase 1-3: EditRecipe, Manhattan grid-snap, adaptive threshold, RAM guardrails, and cache v3."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw
from shapely.geometry import Polygon, box

from antenna_cli.engine import hfss
from antenna_cli.errors import AntennaError
from antenna_cli.families.image_based import ImageRadiator
from antenna_cli.gui.pretrace import canvas_to_image_xy, normalize_crop_box
from antenna_cli.image import EditRecipe, clean_polygon, collapse_collinear, trace
from antenna_cli.kb import get_substrate
from antenna_cli.mesh import estimate_mesh, estimate_ram_gb
from antenna_cli.profile import STUDENT
from antenna_cli.schemas import FabClass, Spec


def _make_grid_png(path: Path) -> Path:
    im = Image.new("L", (120, 120), color=255)
    draw = ImageDraw.Draw(im)
    # Draw crisp L-shaped pixel patch (12x12 grid, 10px per cell)
    cells = [(2, 2), (3, 2), (4, 2), (2, 3), (2, 4), (3, 4), (4, 4), (4, 3)]
    for r, c in cells:
        draw.rectangle([c * 10, r * 10, (c + 1) * 10 - 1, (r + 1) * 10 - 1], fill=0)
    # Clutter island in bottom-left corner
    draw.rectangle([2, 100, 16, 114], fill=0)
    im.save(path)
    return path


def _make_uneven_qr_png(path: Path) -> Path:
    yy, xx = np.mgrid[0:120, 0:120]
    # Strong left-to-right shadow gradient across paper background
    bg = np.clip(140 + (xx / 120.0) * 105, 0, 255).astype(np.uint8)
    arr = bg.copy()
    arr[20:40, 20:40] = 40
    arr[20:40, 80:100] = 40
    arr[80:100, 20:40] = 40
    arr[50:70, 50:70] = 40
    Image.fromarray(arr, mode="L").save(path)
    return path


def _all_edges_manhattan(poly: Polygon) -> bool:
    for ring in [poly.exterior, *poly.interiors]:
        pts = list(ring.coords)
        for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:], strict=True):
            if abs(x1 - x0) > 1e-6 and abs(y1 - y0) > 1e-6:
                return False
    return True


def test_edit_recipe_json_roundtrip() -> None:
    r = EditRecipe(
        route="grid",
        crop_xyxy_px=(10, 20, 110, 115),
        threshold_mode="adaptive",
        adaptive_block_px=31,
        adaptive_offset=6.5,
        drop_components=(1, 2),
        grid_rows=12,
        grid_cols=12,
        preserve_corners=True,
        bridge=True,
        ram_limit_gb=11.0,
    )
    r2 = EditRecipe.from_json(r.to_json())
    assert r2 == r


def test_manhattan_grid_snap_crop_and_drop_islands(tmp_path: Path) -> None:
    png = _make_grid_png(tmp_path / "grid.png")
    res = trace(png, grid_size=(12, 12), keep="all", drop_components=(1,))
    assert res.report["manhattan"] is True
    assert res.report["components_dropped_by_user"] == 1
    assert isinstance(res.geometry, Polygon)
    assert _all_edges_manhattan(res.geometry)

    # Crop removes clutter before tracing
    res_crop = trace(png, manhattan=True, crop_xyxy_px=(15, 15, 60, 60), keep="largest")
    assert isinstance(res_crop.geometry, Polygon)
    assert _all_edges_manhattan(res_crop.geometry)


def test_adaptive_threshold_handles_shadow_gradient(tmp_path: Path) -> None:
    png = _make_uneven_qr_png(tmp_path / "shadow.png")
    res = trace(
        png, threshold_mode="adaptive", adaptive_block_px=25, adaptive_offset=10.0, keep="all"
    )
    assert res.report["mask_source"] == "adaptive"
    assert res.report["components_kept"] >= 4


def test_collapse_collinear_and_preserve_corners() -> None:
    # Square with redundant mid-edge points on every side
    p = Polygon([(0, 0), (5, 0), (10, 0), (10, 5), (10, 10), (5, 10), (0, 10), (0, 5), (0, 0)])
    cc = collapse_collinear(p)
    assert len(cc.exterior.coords) == 5  # 4 corners + closing vertex
    cleaned, rep = clean_polygon(p, FabClass.LAB, preserve_corners=True)
    assert rep["preserve_corners"] is True
    assert rep["fidelity"]["iou"] == 1.0
    assert _all_edges_manhattan(cleaned)  # type: ignore[arg-type]


def test_vtracer_backend_fails_loudly_instead_of_silent_otsu(tmp_path: Path) -> None:
    png = _make_grid_png(tmp_path / "g.png")
    with pytest.raises(AntennaError) as exc:
        trace(png, backend="vtracer")
    assert exc.value.subcode == "BACKEND_NOT_IMPLEMENTED"


def test_cache_v3_and_ram_plan_and_estimate() -> None:
    assert hfss.CACHE_VERSION == 3
    p_low = hfss.ram_plan(20_000, tasks=2)
    p_high = hfss.ram_plan(170_000, tasks=4)
    assert p_low["solver"] == "direct"
    assert p_high["solver"] == "iterative"
    assert p_high["tasks"] == 1
    assert p_high["max_passes"] <= 8

    spec = Spec(freq_ghz=2.45, substrate="fr4", fab_class=FabClass.LAB)
    sub = get_substrate("fr4").to_substrate()
    d = ImageRadiator().build(spec, sub, outline=box(0, 0, 12, 12))
    k1 = hfss.cache_key(d, STUDENT, fine=False, farfield=False, solver_plan=p_low)
    k2 = hfss.cache_key(d, STUDENT, fine=False, farfield=False, solver_plan=p_high)
    assert k1 != k2
    est = estimate_mesh(d, STUDENT)
    ram = estimate_ram_gb(d, est, tasks=1)
    assert ram > 0.5


def test_pretrace_canvas_coordinate_helpers() -> None:
    assert canvas_to_image_xy(50, 25, canvas_w=100, canvas_h=100, img_w=200, img_h=400) == (
        100,
        100,
    )
    assert normalize_crop_box(90, 80, 10, 20, img_w=100, img_h=100) == (10, 20, 90, 80)
