"""New families: equations, geometry, routing, and wideband / CP verdict logic."""

import math

import numpy as np
import pytest
from shapely.geometry import Point

from antenna_cli import kb
from antenna_cli.analysis import compute_metrics, evaluate
from antenna_cli.drc import check_design
from antenna_cli.engine.fake import response
from antenna_cli.families import families, get_family
from antenna_cli.families.broadband import sierpinski
from antenna_cli.families.compact import meander_path
from antenna_cli.geometry import from_models
from antenna_cli.recommend import recommend
from antenna_cli.schemas import Spec, Via
from antenna_cli.synth import equations as eq

FR4 = kb.get_substrate("fr4").to_substrate()


def test_every_kb_type_with_a_family_is_registered():
    for t in kb.types().values():
        if t.family:
            assert t.family in families(), t.id


def test_every_technique_names_real_families():
    for tech in kb.techniques().values():
        for fam in tech.families:
            assert fam in families(), (tech.id, fam)


def test_sierpinski_formula_reproduces_puente_bands():
    # Puente's 88.9 mm gasket: bands near 1.74, 3.51, 6.95, 13.89 GHz (n = 1..4), in air (er = 1).
    h = 88.9
    for n, published in zip(range(1, 5), (1.74, 3.51, 6.95, 13.89), strict=True):
        assert 0.26 * eq.C_MM_GHZ / h * 2**n == pytest.approx(published, rel=0.02)
    assert eq.sierpinski_height_mm(1.74, 1.0, band=1) == pytest.approx(h, rel=0.02)


def test_disc_monopole_radius_is_in_the_published_fr4_range():
    # Printed FR-4 UWB discs with a 3.1 GHz lower edge use radii of roughly 8-12 mm.
    a = eq.disc_monopole_radius_mm(3.1, 4.4)
    assert 7.5 < a < 12.5
    assert eq.disc_monopole_f_low_ghz(a, 4.4) == pytest.approx(3.1, rel=1e-9)


def test_ifa_length_matches_reference_example():
    # rfpcb.org: 2.45 GHz on FR-4 gives a total electrical path of about 17-18 mm.
    assert 16.0 < eq.ifa_total_length_mm(2.45, 4.4) < 19.5


def test_truncated_corner_size_is_plausible():
    side = 28.0
    q = eq.patch_q_estimate(2.45, 4.4, 1.524)
    c = eq.truncated_corner_mm(side, q)
    assert c**2 / side**2 == pytest.approx(1 / (2 * q))
    assert 1.5 < c < 6.0


def test_sierpinski_has_3_to_the_n_triangles():
    tris = sierpinski((0.0, 0.0), 40.0, 3)
    assert len(tris) == 27
    full = 0.5 * 40.0 * (2 * 40.0 * math.tan(math.radians(30)))
    assert sum(t.area for t in tris) == pytest.approx(full * (3 / 4) ** 3)


def test_meander_path_has_exact_length():
    pts = meander_path(0, 0, 50.0, 6.0, 2.5)
    length = sum(math.dist(a, b) for a, b in zip(pts[:-1], pts[1:], strict=True))
    assert length == pytest.approx(50.0)


def test_ifa_via_sits_on_both_layers_and_drc_catches_a_bad_one():
    d = get_family("ifa-printed").build(Spec(freq_ghz=2.45), FR4)
    assert len(d.vias) == 1 and check_design(d)["ok"]
    via = d.vias[0]
    assert from_models(d.layers["bottom"]).contains(Point(via.x_mm, via.y_mm))
    moved = d.model_copy(
        update={"vias": [Via(x_mm=d.board_mm[0] - 1, y_mm=d.board_mm[1] - 1, drill_mm=0.6)]}
    )
    assert any("not fully on" in v for v in check_design(moved)["violations"])
    tiny = d.model_copy(update={"vias": [via.model_copy(update={"drill_mm": 0.1})]})
    assert any("drill" in v for v in check_design(tiny)["violations"])


@pytest.mark.parametrize(
    "fid", ["patch-shorted", "patch-u-slot", "patch-triangular", "patch-e-shaped"]
)
@pytest.mark.parametrize("sub_id,freq_ghz", [("fr4", 2.45), ("ro4003c", 5.8)])
def test_patch_variants_build_clean_and_match_their_own_f0_model(fid, sub_id, freq_ghz):
    sub = kb.get_substrate(sub_id).to_substrate()
    fam = get_family(fid)
    d = fam.build(Spec(freq_ghz=freq_ghz, substrate=sub_id), sub)
    result = check_design(d)
    assert result["ok"], (fid, sub_id, result["violations"])
    assert fam.f0_model(d) == pytest.approx(freq_ghz, rel=1e-6)


def test_shorted_patch_is_about_half_the_length_of_an_unshorted_patch():
    f, er, h = 2.45, 4.4, 1.524
    w = eq.patch_width_mm(f, er)
    shorted = eq.shorted_patch_length_mm(f, er, w, h)
    unshorted = eq.patch_length_mm(f, er, w, h)
    assert 0.4 < shorted / unshorted < 0.6
    assert eq.shorted_patch_resonant_freq_ghz(shorted, er, w, h) == pytest.approx(f, rel=1e-9)


def test_shorted_patch_via_wall_sits_on_both_layers():
    d = get_family("patch-shorted").build(Spec(freq_ghz=2.45), FR4)
    assert len(d.vias) >= 3
    bottom = from_models(d.layers["bottom"])
    top = from_models(d.layers["top"])
    for via in d.vias:
        assert bottom.contains(Point(via.x_mm, via.y_mm))
        assert top.contains(Point(via.x_mm, via.y_mm))


def test_u_slot_patch_has_a_slot_cut_into_the_patch():
    plain = get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)
    slotted = get_family("patch-u-slot").build(Spec(freq_ghz=2.45), FR4)
    assert from_models(slotted.layers["top"]).area < from_models(plain.layers["top"]).area


def test_e_shaped_patch_has_two_slots_cut_into_the_patch():
    plain = get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)
    slotted = get_family("patch-e-shaped").build(Spec(freq_ghz=2.45), FR4)
    assert from_models(slotted.layers["top"]).area < from_models(plain.layers["top"]).area


def test_notched_disc_monopole_keeps_the_disc_sizing_but_removes_a_slot():
    spec = Spec(freq_ghz=3.1, bandwidth_mhz=600, substrate="fr4")
    plain = get_family("monopole-disc-uwb").build(spec, FR4)
    notched = get_family("monopole-disc-uwb-notched").build(spec, FR4)
    assert notched.params["radius_mm"] == pytest.approx(plain.params["radius_mm"])
    assert notched.spec.match_mode == "lower_edge"
    assert from_models(notched.layers["top"]).area < from_models(plain.layers["top"]).area
    assert check_design(notched)["ok"]
    assert get_family("monopole-disc-uwb-notched").f0_model(notched) == pytest.approx(
        spec.freq_ghz, rel=1e-6
    )


def test_triangular_patch_side_scales_as_one_over_frequency():
    a1 = eq.triangular_patch_side_mm(2.45, 4.4)
    a2 = eq.triangular_patch_side_mm(4.90, 4.4)
    assert a2 == pytest.approx(a1 / 2, rel=1e-9)


def test_antipodal_families_put_arms_on_opposite_layers():
    for fid in ("dipole-printed", "bowtie", "vivaldi-antipodal"):
        d = get_family(fid).build(Spec(freq_ghz=3.0), FR4)
        xc = d.board_mm[0] / 2
        top, bottom = from_models(d.layers["top"]), from_models(d.layers["bottom"])
        assert top.bounds[2] - xc > 0.8 * (xc - top.bounds[0]), fid  # top reaches +x
        assert xc - bottom.bounds[0] > 0.8 * (bottom.bounds[2] - xc), fid  # bottom reaches -x


@pytest.mark.parametrize(
    "fid", ["monopole-disc-uwb", "monopole-disc-uwb-notched", "vivaldi-antipodal"]
)
def test_wideband_families_use_lower_edge_mode(fid):
    d = get_family(fid).build(Spec(freq_ghz=3.1, bandwidth_mhz=7500), FR4)
    assert d.spec.match_mode == "lower_edge"
    assert d.spec.band_ghz() == pytest.approx((3.1, 10.6))
    lo, hi = d.spec.sweep_ghz()
    assert lo < 3.1 and hi > 10.6


def test_cp_patch_forces_circular_and_cp_spec_routes_to_it():
    d = get_family("patch-cp-truncated").build(Spec(freq_ghz=1.575), FR4)
    assert d.spec.polarization == "circular"
    c = recommend(Spec(freq_ghz=1.575, polarization="circular"))
    assert {x.type_id for x in c} == {"patch-cp-truncated"}
    linear = recommend(Spec(freq_ghz=2.45), limit=0)
    assert all(x.type_id != "patch-cp-truncated" for x in linear)


def test_uwb_spec_routes_to_very_wideband_types():
    c = recommend(Spec(freq_ghz=3.1, bandwidth_mhz=7500), limit=0)
    accepted = {x.type_id for x in c if x.accepted}
    assert accepted and accepted <= {
        "monopole-disc-uwb",
        "monopole-disc-uwb-notched",
        "vivaldi-antipodal",
    }


F = np.linspace(2.0, 12.0, 801)


def test_lower_edge_verdict():
    spec = Spec(freq_ghz=3.1, bandwidth_mhz=2000, match_mode="lower_edge", f0_tol_pct=2.0)
    s11 = response(F, 4.0, 1.2, 1.0)  # very low Q: wide band around 4 GHz
    m = compute_metrics(F, s11, spec, engine="fake")
    assert m.lower_edge_ghz is not None and m.lower_edge_ghz < 4.0
    v = evaluate(spec, m, F, s11, simulated=False)
    names = {c.name for c in v.checks}
    assert "lower_edge" in names and "f0_within_tolerance" not in names


def test_circular_polarization_fails_without_axial_ratio_and_passes_with_it():
    spec = Spec(freq_ghz=2.45, polarization="circular")
    s11 = response(F, 2.45, 25.0, 1.0)
    m = compute_metrics(F, s11, spec, engine="hfss")
    v = evaluate(spec, m, F, s11, simulated=True)
    ar = next(c for c in v.checks if c.name == "axial_ratio")
    assert not ar.passed and "not computed" in str(ar.achieved)
    assert not v.passed
    m2 = compute_metrics(F, s11, spec, engine="hfss", axial_ratio_db=1.8)
    assert evaluate(spec, m2, F, s11, simulated=True).passed


@pytest.mark.parametrize(
    "fid,spec",
    [
        ("dipole-printed", Spec(freq_ghz=2.45, substrate="fr4")),
        ("bowtie", Spec(freq_ghz=2.45, substrate="fr4")),
        ("ifa-printed", Spec(freq_ghz=2.45, substrate="fr4")),
        ("monopole-meander", Spec(freq_ghz=2.45, substrate="fr4")),
        ("fractal-sierpinski", Spec(freq_ghz=2.45, substrate="fr4")),
        ("patch-shorted", Spec(freq_ghz=2.45, substrate="fr4")),
        ("patch-u-slot", Spec(freq_ghz=2.45, substrate="fr4")),
        ("patch-triangular", Spec(freq_ghz=2.45, substrate="fr4")),
        ("patch-e-shaped", Spec(freq_ghz=2.45, substrate="fr4")),
        (
            "monopole-disc-uwb-notched",
            Spec(freq_ghz=3.1, bandwidth_mhz=600, substrate="fr4", f0_tol_pct=2.0),
        ),
        # The fake engine models every "very_wide" type as a fixed-Q=3 resonator (see
        # Q_BY_CLASS in engine/fake.py): its continuous -10 dB band tops out around 750 MHz
        # near 3 GHz no matter how scale/match are tuned, so the requested bandwidth here
        # must stay under that synthetic ceiling for the loop to be solvable at all.
        (
            "monopole-disc-uwb",
            Spec(freq_ghz=3.1, bandwidth_mhz=600, substrate="fr4", f0_tol_pct=2.0),
        ),
        (
            "vivaldi-antipodal",
            Spec(freq_ghz=3.0, bandwidth_mhz=600, substrate="ro4003c", f0_tol_pct=2.0),
        ),
    ],
)
def test_new_families_tune_to_spec_on_the_fake_engine(tmp_path, fid, spec):
    from antenna_cli.design import create_design
    from antenna_cli.store import Store
    from antenna_cli.tune import tune

    bundle = create_design(spec, family_id=fid)
    result = tune(Store(tmp_path / "h"), bundle.design, engine="fake", max_iter=10)
    assert result.passed, (fid, result.reason, [s.__dict__ for s in result.steps])
    assert result.verdict is not None and result.verdict.simulated is False


def test_fab_export_writes_a_drill_file_for_vias(tmp_path):
    from antenna_cli.fab import export_fab
    from antenna_cli.schemas import Check, Verdict

    d = get_family("ifa-printed").build(Spec(freq_ghz=2.45), FR4)
    v = Verdict(passed=True, engine="hfss", checks=[Check(name="x", passed=True)], simulated=True)
    man = export_fab(d, v, "run1", tmp_path / "fab")
    drl = next(f for f in man["files"] if f.endswith(".drl"))
    from gerbonara import ExcellonFile

    holes = ExcellonFile.open(tmp_path / "fab" / drl).objects
    assert len(holes) == 1 and holes[0].aperture.diameter == pytest.approx(0.6)
    assert "Plated vias: 1" in (tmp_path / "fab" / "FABRICATION_NOTES.md").read_text()
