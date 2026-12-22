"""Tuner resonance guard on recorded HFSS curves, and the image-slot feed geometry."""

from pathlib import Path

import pytest
from shapely.geometry import Point

from antenna_cli import kb
from antenna_cli.drc import check_design
from antenna_cli.errors import AntennaError
from antenna_cli.families import get_family
from antenna_cli.geometry import from_models
from antenna_cli.image import trace
from antenna_cli.schemas import Spec
from antenna_cli.tune.loop import RESONANCE_MAX_DB, resonance_found, scan_resonance
from hfss_data import curve

SILHOUETTE = Path(__file__).resolve().parents[1] / "golden" / "families" / "silhouette.png"
FR4 = kb.get_substrate("fr4").to_substrate()


@pytest.mark.parametrize(
    "name,found",
    [
        ("patch_shorted_fine_converged", True),
        ("patch_rect_off_target", True),
        ("image_slot_no_resonance", False),  # best -2.2 dB, at the sweep edge
        ("slot_edge_minimum", False),  # minimum on the last sweep point
    ],
)
def test_resonance_guard_on_real_hfss_curves(name, found):
    assert resonance_found(*curve(name)) is found


def test_scan_picks_the_deepest_interior_minimum():
    f, s11 = curve("patch_rect_off_target")
    hit = scan_resonance(f, s11)
    assert hit is not None and hit[1] <= RESONANCE_MAX_DB
    assert hit[0] == pytest.approx(2.352, abs=0.005)  # the recorded HFSS resonance
    assert scan_resonance(*curve("image_slot_no_resonance")) is None


def test_scan_takes_the_fundamental_not_the_deeper_higher_mode():
    """Real slot wide scan: -7.3 dB at 3.83 GHz and a deeper -14.8 dB mode at 6.01 GHz."""
    hit = scan_resonance(*curve("slot_wide_scan"))
    assert hit is not None and hit[0] == pytest.approx(3.83, abs=0.02)


@pytest.fixture(scope="module")
def slot_design():
    outline = trace(SILHOUETTE).geometry
    spec = Spec(freq_ghz=2.45, size_mm=(70, 70), substrate="fr4", role="slot")
    return get_family("image-slot").build(spec, FR4, outline=outline)


def test_image_slot_long_axis_crosses_the_feed(slot_design):
    p = slot_design.params
    assert p["rotated"] is True  # the 2:1 silhouette stands upright in the image
    assert p["slot_class"] == "wide" and p["slot_aspect"] < 3
    assert any("wide slot" in n for n in slot_design.notes)


def test_image_slot_stub_ends_over_ground_beyond_the_slot(slot_design):
    top = from_models(slot_design.layers["top"])
    ground = from_models(slot_design.layers["bottom"])
    slot_far_edge = max(y for ring in ground.interiors for _, y in ring.coords)
    tip = top.bounds[3]
    assert tip > slot_far_edge + 10  # about lambda_g/4 past the slot's far edge
    assert ground.contains(Point(slot_design.port.x_mm, tip - 0.01))
    assert check_design(slot_design)["ok"]


def test_image_slot_ground_is_sized_to_the_slot_not_the_limit(slot_design):
    assert slot_design.board_mm[0] < 70 and slot_design.board_mm[1] < 70


def test_image_slot_offset_and_stub_width_are_tunable_and_kept(slot_design):
    fam = get_family("image-slot")
    moved = fam.rebuild_params(slot_design, {"offset": 0.4, "stub_w": 2.5})
    assert moved.port.x_mm > slot_design.port.x_mm
    assert moved.params["stub_w_factor"] == 2.5 and check_design(moved)["ok"]
    rescaled = fam.rebuild(moved, scale=1.1)  # the tuner's rebuild keeps both knobs
    assert rescaled.params["feed_offset"] == 0.4 and rescaled.params["stub_w_factor"] == 2.5
    with pytest.raises(AntennaError):
        fam.rebuild_params(slot_design, {"height": 1.0})
