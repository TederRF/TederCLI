import pytest
from shapely.geometry import Polygon

from antenna_cli.errors import AntennaError
from antenna_cli.recommend import recommend
from antenna_cli.schemas import Spec

SQUARE = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])


def test_compact_2p45_ghz_prefers_fr4_and_fits_the_board():
    c = recommend(Spec(freq_ghz=2.45, size_mm=(40.0, 40.0)))
    best = c[0]
    assert best.accepted and best.substrate_id == "fr4"
    # A 2.45 GHz rectangular/circular patch needs about 46x42 mm of board (see
    # families.patch), so it cannot win a 40x40 mm spec: a compact wire-on-board type
    # (monopole, meander or IFA) is the only kind that fits, and the three tie on score.
    assert best.type_id in {"monopole-printed", "monopole-meander", "ifa-printed"}
    assert best.board_mm[0] <= 40 and best.board_mm[1] <= 40
    assert best.reasons


def test_28_ghz_avoids_lossy_fr4_and_picks_a_thin_stock_laminate():
    c = recommend(Spec(freq_ghz=28.0))
    assert c[0].substrate_id != "fr4"
    assert c[0].h_mm is not None and c[0].h_mm < 0.5
    assert any("instead of the" in r for r in c[0].reasons)


def test_default_thickness_is_kept_when_valid():
    c = recommend(Spec(freq_ghz=2.45, substrate="fr4"))
    assert c[0].h_mm == 1.524


def test_wide_bandwidth_rejects_patches():
    c = recommend(Spec(freq_ghz=2.45, bandwidth_mhz=600.0), limit=0)
    for cand in c:
        if cand.type_id.startswith("patch"):
            assert not cand.accepted
    best = c[0]
    # monopole-printed, the disc-UWB monopole and the antipodal Vivaldi all clear a
    # 600 MHz requirement and tie on score; any of the three is a correct answer.
    assert best.accepted
    assert best.type_id in {"monopole-printed", "monopole-disc-uwb", "vivaldi-antipodal"}


def test_image_routes_to_the_matching_role():
    for role, fam in (
        ("radiator", "image-radiator"),
        ("slot", "image-slot"),
        ("ground-cut", "image-ground-cut"),
    ):
        c = recommend(Spec(freq_ghz=2.45, role=role), outline=SQUARE)
        assert {x.family for x in c} == {fam}


def test_unverified_substrates_are_never_recommended_by_default():
    c = recommend(Spec(freq_ghz=2.45), limit=0)
    assert all(x.substrate_id != "pyralux_ap" for x in c)


def test_deterministic():
    a = [x.to_dict() for x in recommend(Spec(freq_ghz=5.8, size_mm=(50.0, 50.0)))]
    b = [x.to_dict() for x in recommend(Spec(freq_ghz=5.8, size_mm=(50.0, 50.0)))]
    assert a == b


@pytest.mark.parametrize(
    "spec,subcode",
    [
        (Spec(freq_ghz=2.45, size_mm=(5.0, 5.0)), "SPEC_INFEASIBLE"),
        (Spec(freq_ghz=2.45, flexible=True), "NO_CANDIDATE"),
        (Spec(freq_ghz=2.45, gain_min_dbi=15.0), "SPEC_INFEASIBLE"),
        (Spec(freq_ghz=2.45, type="vivaldi"), "NO_CANDIDATE"),
    ],
)
def test_impossible_specs_fail_clearly(spec, subcode):
    with pytest.raises(AntennaError) as e:
        recommend(spec)
    assert e.value.subcode == subcode
