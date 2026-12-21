import pytest
from PIL import Image, ImageDraw

from antenna_cli.design import create_design
from antenna_cli.image import trace
from antenna_cli.schemas import Spec
from antenna_cli.store import Store
from antenna_cli.tune import tune


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "home")


@pytest.mark.parametrize("family", ["patch-rect", "patch-circular", "monopole-printed", "slot"])
def test_tuning_converges_on_the_fake_engine(store, family):
    spec = Spec(freq_ghz=2.45, size_mm=(80.0, 80.0), substrate="fr4")
    bundle = create_design(spec, family_id=family)
    result = tune(store, bundle.design, engine="fake", max_iter=8)
    assert result.passed, result.reason
    assert len(result.steps) >= 2  # the fake engine hides a 4 % shift, so one pass is not enough
    assert result.verdict is not None and result.verdict.simulated is False
    assert result.metrics is not None
    assert abs(result.metrics.f0_ghz - 2.45) / 2.45 <= 0.01


def test_image_radiator_tunes_and_is_flagged_not_simulated(store, tmp_path):
    img = Image.new("RGB", (200, 200), "white")
    d = ImageDraw.Draw(img)
    d.ellipse((60, 20, 140, 100), fill="black")
    for x in (65, 90, 115):
        d.rectangle((x, 90, x + 20, 190), fill="black")
    p = tmp_path / "octo.png"
    img.save(p)
    outline = trace(p).geometry
    spec = Spec(freq_ghz=2.45, size_mm=(60.0, 60.0), substrate="fr4", role="radiator")
    bundle = create_design(spec, outline=outline)
    assert bundle.design.family == "image-radiator"
    result = tune(store, bundle.design, engine="fake", max_iter=8)
    assert result.passed, result.reason
    assert result.verdict is not None and result.verdict.simulated is False
    assert any("test double" in s for s in result.verdict.suggestions)


def test_impossible_spec_ends_in_an_honest_failure(store):
    spec = Spec(freq_ghz=2.45, size_mm=(80.0, 80.0), substrate="fr4", s11_max_db=-10.0)
    bundle = create_design(spec, family_id="patch-rect")
    result = tune(store, bundle.design, engine="fake", max_iter=1)
    assert result.passed is False
    assert "iteration budget" in result.reason


def test_gain_requirement_does_not_block_s11_tuning(store):
    """Gain needs a far-field solve; tuning converges on S11 and reports why it is not passed."""
    spec = Spec(freq_ghz=2.45, size_mm=(80.0, 80.0), substrate="fr4", gain_min_dbi=3.0)
    bundle = create_design(spec, family_id="patch-rect")
    result = tune(store, bundle.design, engine="fake", max_iter=8)
    assert result.passed is False  # the fake engine has no far field: never a false pass
    assert "far-field" in result.reason
    assert len(result.steps) < 8  # stopped when S11 met the spec, not on the budget
    failed = {c.name for c in result.verdict.checks if not c.passed}
    assert failed == {"gain"}


def test_deferred_farfield_checks():
    from antenna_cli.schemas import Check, Verdict
    from antenna_cli.tune.loop import _spec_checks_pass, needs_farfield

    v = Verdict(
        passed=False,
        engine="hfss",
        simulated=True,
        checks=[
            Check(name="converged", passed=False, achieved="", required=""),
            Check(name="f0_within_tolerance", passed=True, achieved="", required=""),
            Check(name="gain", passed=False, achieved="", required=""),
        ],
    )
    assert not _spec_checks_pass(v)
    assert _spec_checks_pass(v, defer_farfield=True)
    assert needs_farfield(Spec(freq_ghz=2.45, polarization="circular"))
    assert not needs_farfield(Spec(freq_ghz=2.45))
