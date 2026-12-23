"""Family equations, geometry and recommender routing for the HFSS-validated families."""

import pytest
from shapely.geometry import Point

from antenna_cli import kb
from antenna_cli.drc import check_design
from antenna_cli.errors import AntennaError
from antenna_cli.families import families, get_family
from antenna_cli.geometry import from_models
from antenna_cli.recommend import recommend
from antenna_cli.schemas import Spec
from antenna_cli.synth import equations as eq

FR4 = kb.get_substrate("fr4").to_substrate()
GOLDEN_FAMILIES = {
    "patch-rect",
    "patch-shorted",
    "patch-u-slot",
    "slot",
    "dipole-printed",
    "image-ground-cut",
}


def test_only_hfss_validated_families_are_registered():
    assert set(families()) >= GOLDEN_FAMILIES
    assert set(families()) - GOLDEN_FAMILIES <= {
        "image-radiator",
        "image-slot",
        "slot-switched",
        "mimo-patch-2",
    }


def test_every_kb_type_with_a_family_is_registered():
    for t in kb.types().values():
        assert t.family in families(), t.id


def test_every_technique_names_real_families():
    for tech in kb.techniques().values():
        assert tech.families
        for fam in tech.families:
            assert fam in families(), (tech.id, fam)


@pytest.mark.parametrize("fid", ["patch-shorted", "patch-u-slot"])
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


def test_antipodal_dipole_puts_arms_on_opposite_layers():
    d = get_family("dipole-printed").build(Spec(freq_ghz=3.0), FR4)
    xc = d.board_mm[0] / 2
    top, bottom = from_models(d.layers["top"]), from_models(d.layers["bottom"])
    assert top.bounds[2] - xc > 0.8 * (xc - top.bounds[0])  # top reaches +x
    assert xc - bottom.bounds[0] > 0.8 * (bottom.bounds[2] - xc)  # bottom reaches -x


def test_circular_polarization_is_refused():
    with pytest.raises(AntennaError) as e:
        recommend(Spec(freq_ghz=1.575, polarization="circular"))
    assert e.value.subcode == "UNSUPPORTED_SPEC"


def test_fab_export_writes_a_drill_file_for_vias(tmp_path):
    from gerbonara import ExcellonFile

    from antenna_cli.fab import export_fab
    from antenna_cli.schemas import Check, Verdict

    d = get_family("patch-shorted").build(Spec(freq_ghz=2.45), FR4)
    v = Verdict(passed=True, engine="hfss", checks=[Check(name="x", passed=True)], simulated=True)
    man = export_fab(d, v, "run1", tmp_path / "fab")
    drl = next(f for f in man["files"] if f.endswith(".drl"))
    holes = ExcellonFile.open(tmp_path / "fab" / drl).objects
    assert len(holes) == len(d.vias)
    assert f"Plated vias: {len(d.vias)}" in (tmp_path / "fab" / "FABRICATION_NOTES.md").read_text()
