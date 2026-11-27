import math

import pytest

from antenna_cli.synth import equations as eq


def test_50_ohm_line_on_fr4_matches_project_feed_width():
    # Project baseline: FR-4 (er 4.4, h 1.524 mm) uses a 2.94 mm 50 ohm feed.
    w = eq.microstrip_width_for_z0(50.0, 4.4, 1.524)
    assert w == pytest.approx(2.94, rel=0.05)


@pytest.mark.parametrize("er,h", [(4.4, 1.524), (3.48, 1.524), (2.2, 0.787)])
def test_width_and_impedance_round_trip(er, h):
    w = eq.microstrip_width_for_z0(50.0, er, h)
    assert eq.microstrip_z0(er, w, h) == pytest.approx(50.0, rel=0.02)


def test_balanis_patch_example():
    # Balanis worked example: 10 GHz, er 2.2, h 1.588 mm -> W = 11.86 mm, L = 9.06 mm.
    w = eq.patch_width_mm(10.0, 2.2)
    assert w == pytest.approx(11.86, rel=0.01)
    length = eq.patch_length_mm(10.0, 2.2, w, 1.588)
    assert length == pytest.approx(9.06, rel=0.02)


def test_patch_frequency_round_trip():
    w = eq.patch_width_mm(2.45, 4.4)
    length = eq.patch_length_mm(2.45, 4.4, w, 1.524)
    assert eq.patch_resonant_freq_ghz(length, 4.4, w, 1.524) == pytest.approx(2.45, rel=1e-9)


def test_inset_depth_matches_resistance_law():
    length = 28.0
    y0 = eq.inset_depth_mm(length, 300.0)
    assert 300.0 * math.cos(math.pi * y0 / length) ** 2 == pytest.approx(50.0, rel=1e-6)
    assert eq.inset_depth_mm(length, 40.0) == 0.0


def test_edge_resistance_is_in_expected_range():
    w = eq.patch_width_mm(2.45, 4.4)
    assert 150 < eq.patch_edge_resistance(2.45, 4.4, w, 1.524) < 700


def test_circular_patch_radius_plausible():
    a = eq.circular_patch_radius_mm(2.45, 4.4, 1.524)
    assert 14 < a < 20


def test_monopole_and_slot_scale_inversely_with_frequency():
    assert eq.monopole_length_mm(1.0, 4.4) == pytest.approx(2 * eq.monopole_length_mm(2.0, 4.4))
    assert eq.slot_length_mm(1.0, 4.4) > eq.slot_length_mm(2.0, 4.4)


def test_thickness_warnings():
    assert eq.check_substrate_thickness(1.524, 2.45, 4.4) == []
    assert eq.check_substrate_thickness(20.0, 2.45, 4.4)
    assert eq.check_substrate_thickness(0.001, 2.45, 4.4)
