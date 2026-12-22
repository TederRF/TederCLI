import math

import pytest

from antenna_cli.errors import AntennaError
from antenna_cli.image import trace
from antenna_cli.image.svg import path_to_subpaths
from antenna_cli.schemas import Spec


def test_svg_relative_curves_and_arcs():
    # quarter-circle arc + cubic + quadratic + smooth variants, all relative
    subs = path_to_subpaths(
        "m0 0 h10 a10 10 0 0 1 10 10 c0 5 -5 10 -10 10 s-10 -5 -10 -10 q0 -5 5 -10 t5 -5 z"
    )
    assert len(subs) == 1 and len(subs[0]) > 40
    xs = [p[0] for p in subs[0]]
    assert max(xs) == pytest.approx(20, abs=1e-6)


def test_svg_arc_area(tmp_path):
    svg = tmp_path / "half.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0 A10 10 0 0 0 20 0 Z"/></svg>'
    )
    assert trace(svg).geometry.area == pytest.approx(math.pi * 100 / 2, rel=0.02)


def test_svg_rotate_matrix_and_fill_none(tmp_path):
    svg = tmp_path / "t.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg">'
        '<rect x="0" y="0" width="10" height="20" transform="rotate(90 5 5)"/>'
        '<rect x="0" y="0" width="100" height="100" fill="none"/>'
        '<polygon points="0,0 4,0 4,4" transform="matrix(1 0 0 1 50 50)"/>'
        '<ellipse cx="80" cy="80" rx="5" ry="2"/>'
        "</svg>"
    )
    r = trace(svg, keep="all")
    assert r.geometry.area == pytest.approx(200 + 8 + math.pi * 10, rel=0.02)


@pytest.mark.parametrize(
    "body,subcode",
    [
        ('<rect width="1" height="1" transform="skewX(10)"/>', "SVG_UNSUPPORTED"),
        ('<use href="#a"/>', "SVG_UNSUPPORTED"),
        ('<path d="M0 0 L"/>', "SVG_MALFORMED"),
        ('<path d="10 10"/>', "SVG_MALFORMED"),
    ],
)
def test_svg_rejections(tmp_path, body, subcode):
    svg = tmp_path / "x.svg"
    svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg">{body}</svg>')
    with pytest.raises(AntennaError) as e:
        trace(svg)
    assert e.value.subcode == subcode


def test_tune_stops_on_wall_time(tmp_path):
    from antenna_cli.design import create_design
    from antenna_cli.store import Store
    from antenna_cli.tune import tune

    b = create_design(Spec(freq_ghz=2.45, substrate="fr4"), family_id="slot")
    res = tune(Store(tmp_path / "h"), b.design, engine="hfss", wall_time_s=0)
    assert not res.passed and "wall-time" in res.reason
