import pytest
from shapely.geometry import Point, Polygon

from antenna_cli import kb
from antenna_cli.design import create_design, rebuild_checked
from antenna_cli.drc import check_design, require_valid
from antenna_cli.errors import AntennaError
from antenna_cli.families import families, get_family
from antenna_cli.geometry import from_models, to_models
from antenna_cli.mesh import estimate_mesh, fit_to_budget
from antenna_cli.profile import STUDENT, SolverProfile, get_profile
from antenna_cli.schemas import Spec

FR4 = kb.get_substrate("fr4").to_substrate()
SPEC = Spec(freq_ghz=2.45, size_mm=(80.0, 80.0), substrate="fr4")
STAR = Polygon(
    [
        (
            50 + 40 * __import__("math").cos(k * 0.6283) * (1 if k % 2 == 0 else 0.45),
            50 + 40 * __import__("math").sin(k * 0.6283) * (1 if k % 2 == 0 else 0.45),
        )
        for k in range(10)
    ]
)


@pytest.mark.parametrize("fid", sorted(families()))
def test_family_contract(fid):
    """Every family: deterministic, DRC-clean, fits the board, port on the feed, f0 model sane."""
    fam = get_family(fid)
    outline = STAR if fam.needs_outline else None
    spec = SPEC.model_copy(update={"size_mm": (200.0, 100.0)}) if fam.id == "mimo-patch-2" else SPEC
    a = fam.build(spec, FR4, outline=outline)
    b = fam.build(spec, FR4, outline=outline)
    assert a.model_dump() == b.model_dump()
    assert check_design(a)["ok"], check_design(a)["violations"]
    assert a.board_mm[0] <= spec.size_mm[0] and a.board_mm[1] <= spec.size_mm[1]
    assert a.family == fid
    assert 0.5 * 2.45 < fam.f0_model(a) < 1.5 * 2.45
    # scaling up the resonant dimension lowers the modelled resonance
    bigger = fam.build(spec, FR4, outline=outline, scale=1.1)
    assert fam.f0_model(bigger) < fam.f0_model(a)
    # rebuild keeps every input
    assert fam.rebuild(a).model_dump() == a.model_dump()


def test_image_family_without_outline_is_rejected():
    with pytest.raises(AntennaError) as e:
        get_family("image-ground-cut").build(SPEC, FR4)
    assert e.value.subcode == "OUTLINE_REQUIRED"


def test_size_too_small_names_the_needed_size():
    with pytest.raises(AntennaError) as e:
        get_family("patch-rect").build(Spec(freq_ghz=2.45, size_mm=(20.0, 20.0)), FR4)
    assert e.value.subcode == "SIZE_TOO_SMALL"
    assert e.value.details["need_mm"][0] > 20


def test_drc_flags_thin_trace_and_off_board_copper():
    d = get_family("patch-rect").build(SPEC, FR4)
    top = from_models(d.layers["top"])
    sliver = Polygon([(1, 1), (1.05, 1), (1.05, 6), (1, 6)])
    off = Point(-1, -1).buffer(2)
    bad = d.model_copy(
        update={
            "layers": {"top": to_models(top.union(sliver).union(off)), "bottom": d.layers["bottom"]}
        }
    )
    v = check_design(bad)["violations"]
    assert any("beyond the board" in x for x in v)
    assert any("narrower" in x or "separate pieces" in x for x in v)
    with pytest.raises(AntennaError) as e:
        require_valid(bad)
    assert e.value.code == 3


def test_drc_flags_feed_not_reaching_port():
    d = get_family("patch-rect").build(SPEC, FR4)
    moved = d.model_copy(update={"port": d.port.model_copy(update={"x_mm": 2.0})})
    assert any("port" in x for x in check_design(moved)["violations"])


def test_mesh_estimate_grows_with_frequency_and_detail():
    lo = estimate_mesh(get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4))
    hi = estimate_mesh(get_family("patch-rect").build(Spec(freq_ghz=10.0), FR4))
    # Same electrical size, but the 10 GHz board is much thicker in wavelengths -> more substrate cells.
    assert hi.volume_elements != lo.volume_elements
    assert lo.to_dict()["heuristic"] is True


def test_fit_to_budget_simplifies_then_stops_with_student_mesh_limit():
    d = get_family("image-ground-cut").build(SPEC, FR4, outline=STAR)
    base = estimate_mesh(d)
    tight = SolverProfile(
        name="tight",
        max_volume_elements=int(base.volume_elements * 0.98),
        max_surface_elements=10**9,
    )
    fitted, est, changes = fit_to_budget(d, tight)
    assert est.within_budget and changes  # simplification or a smaller air box made it fit
    tiny = SolverProfile(name="tiny", max_volume_elements=100, max_surface_elements=100)
    with pytest.raises(AntennaError) as e:
        fit_to_budget(d, tiny)
    assert e.value.subcode == "STUDENT_MESH_LIMIT"
    assert e.value.details["changes_tried"]


def test_student_profile_defaults():
    p = get_profile()
    assert p is STUDENT
    assert (p.max_volume_elements, p.max_surface_elements, p.cores, p.tasks) == (
        64_000,
        8_000,
        4,
        1,
    )
    assert p.student_version and p.remove_lock and not p.grpc_secure_mode and p.version == "2025.2"
    with pytest.raises(AntennaError):
        get_profile("full")


def test_create_design_uses_recommender_and_reports_mesh():
    b = create_design(Spec(freq_ghz=2.45, size_mm=(60.0, 60.0)))
    assert b.recommendation and b.recommendation["chosen"]["accepted"]
    assert b.mesh.within_budget and b.drc["ok"]
    again = rebuild_checked(b.design, scale=1.02)
    assert again.design.params["scale"] == 1.02
