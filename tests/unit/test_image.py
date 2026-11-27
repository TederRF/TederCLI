import math

import pytest
from PIL import Image, ImageDraw
from shapely.geometry import Polygon

from antenna_cli.errors import AntennaError
from antenna_cli.image import clean_polygon, fit_to_extent, trace
from antenna_cli.schemas import FabClass


def _save(tmp_path, name, draw_fn, size=(200, 200), bg="white", mode="RGB"):
    im = Image.new(mode, size, bg)
    draw_fn(ImageDraw.Draw(im))
    p = tmp_path / name
    im.save(p)
    return p


def test_circle_traces_to_roughly_circular_area(tmp_path):
    p = _save(tmp_path, "c.png", lambda d: d.ellipse((40, 40, 160, 160), fill="black"))
    r = trace(p)
    expected = math.pi * 60**2
    assert r.geometry.area == pytest.approx(expected, rel=0.03)
    assert r.width == pytest.approx(120, abs=3)
    assert r.report["mask_source"] == "otsu"


def test_light_shape_on_dark_background(tmp_path):
    p = _save(
        tmp_path, "inv.png", lambda d: d.rectangle((50, 50, 150, 150), fill="white"), bg="black"
    )
    r = trace(p)
    assert r.geometry.area == pytest.approx(100 * 100, rel=0.05)


def test_ring_keeps_its_hole(tmp_path):
    def draw(d):
        d.ellipse((20, 20, 180, 180), fill="black")
        d.ellipse((70, 70, 130, 130), fill="white")

    r = trace(_save(tmp_path, "ring.png", draw))
    assert r.report["holes"] == 1
    assert r.geometry.area < math.pi * 80**2


def test_star_has_ten_corners(tmp_path):
    pts = []
    for k in range(10):
        rad = 90 if k % 2 == 0 else 38
        a = math.pi / 2 + k * math.pi / 5
        pts.append((100 + rad * math.cos(a), 100 - rad * math.sin(a)))
    r = trace(_save(tmp_path, "star.png", lambda d: d.polygon(pts, fill="black")))
    simple, _ = clean_polygon(fit_to_extent(r.geometry, 30.0), FabClass.STANDARD)
    assert len(simple.exterior.coords) - 1 >= 10


def test_alpha_channel_defines_shape(tmp_path):
    im = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((20, 20, 80, 60), fill=(255, 0, 0, 255))
    p = tmp_path / "a.png"
    im.save(p)
    r = trace(p)
    assert r.report["mask_source"] == "alpha"
    assert r.width / r.height == pytest.approx(60 / 40, rel=0.1)


def test_blank_image_is_rejected(tmp_path):
    p = _save(tmp_path, "blank.png", lambda d: None)
    with pytest.raises(AntennaError) as e:
        trace(p)
    assert e.value.subcode == "NO_SHAPE"


def test_corrupt_and_unsupported_files_are_rejected(tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    with pytest.raises(AntennaError) as e:
        trace(bad)
    assert e.value.subcode == "IMAGE_UNREADABLE"
    txt = tmp_path / "x.gif"
    txt.write_bytes(b"GIF89a")
    with pytest.raises(AntennaError) as e2:
        trace(txt)
    assert e2.value.subcode == "IMAGE_UNSUPPORTED"
    with pytest.raises(AntennaError) as e3:
        trace(tmp_path / "missing.png")
    assert e3.value.subcode == "IMAGE_NOT_FOUND"


def test_keep_largest_drops_specks_and_keep_all_keeps_big_parts(tmp_path):
    def draw(d):
        d.rectangle((10, 10, 90, 90), fill="black")
        d.rectangle((120, 120, 190, 190), fill="black")

    p = _save(tmp_path, "two.png", draw)
    assert trace(p).report["components_kept"] == 1
    assert trace(p, keep="all").report["components_kept"] == 2


def test_svg_path_with_curves_and_hole(tmp_path):
    svg = tmp_path / "s.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path d="M10 10 H90 V90 H10 Z M30 30 H70 V70 H30 Z"/></svg>'
    )
    r = trace(svg)
    assert r.geometry.area == pytest.approx(80 * 80 - 40 * 40, rel=1e-6)
    assert r.report["holes"] == 1


def test_svg_circle_and_transform(tmp_path):
    svg = tmp_path / "c.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><g transform="translate(50 50) scale(2)">'
        '<circle cx="0" cy="0" r="10"/></g></svg>'
    )
    assert trace(svg).geometry.area == pytest.approx(math.pi * 20**2, rel=0.01)


def test_svg_with_entities_is_rejected(tmp_path):
    svg = tmp_path / "evil.svg"
    svg.write_text('<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]><svg>&a;</svg>')
    with pytest.raises(AntennaError) as e:
        trace(svg)
    assert e.value.subcode == "SVG_UNSAFE"


def test_svg_without_shapes_and_malformed(tmp_path):
    empty = tmp_path / "e.svg"
    empty.write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>')
    with pytest.raises(AntennaError) as e:
        trace(empty)
    assert e.value.subcode == "NO_SHAPE"
    broken = tmp_path / "b.svg"
    broken.write_text("<svg><path")
    with pytest.raises(AntennaError) as e2:
        trace(broken)
    assert e2.value.subcode == "SVG_MALFORMED"


def test_fit_to_extent_scales_longest_side():
    g = fit_to_extent(Polygon([(0, 0), (10, 0), (10, 5), (0, 5)]), 30.0)
    minx, miny, maxx, maxy = g.bounds
    assert (minx, miny) == (0, 0)
    assert maxx == pytest.approx(30.0)
    assert maxy == pytest.approx(15.0)


def test_clean_removes_thin_protrusion_and_reports():
    body = Polygon([(0, 0), (20, 0), (20, 20), (0, 20)])
    spike = Polygon([(20, 10), (30, 10), (30, 10.05), (20, 10.05)])  # 0.05 mm wide
    cleaned, rep = clean_polygon(body.union(spike), FabClass.STANDARD)
    assert cleaned.bounds[2] < 21
    assert rep["vertices_after"] <= rep["vertices_before"]


def test_clean_rejects_outline_that_vanishes():
    tiny = Polygon([(0, 0), (0.05, 0), (0.05, 0.05), (0, 0.05)])
    with pytest.raises(AntennaError) as e:
        clean_polygon(tiny, FabClass.STANDARD)
    assert e.value.subcode == "OUTLINE_TOO_FINE"


def test_clean_closes_narrow_gap():
    left = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
    right = Polygon([(10.05, 0), (20, 0), (20, 10), (10.05, 10)])
    cleaned, _ = clean_polygon(left.union(right), FabClass.STANDARD)
    assert cleaned.geom_type == "Polygon"
