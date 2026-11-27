import numpy as np
import pytest

from antenna_cli.analysis import compute_metrics, evaluate, read_touchstone, write_touchstone
from antenna_cli.engine.fake import response
from antenna_cli.errors import AntennaError
from antenna_cli.schemas import Spec
from antenna_cli.tune.loop import Step, next_knobs

F = np.linspace(2.0, 3.0, 201)


def test_metrics_find_resonance_and_bandwidth():
    s11 = response(F, 2.45, 10.0, 1.0)
    m = compute_metrics(F, s11, Spec(freq_ghz=2.45), engine="fake")
    assert m.f0_ghz == pytest.approx(2.45, abs=0.005)
    assert m.s11_at_f0_db < -30
    assert 0 < m.bandwidth_mhz < 1000
    assert m.spurious_resonances == []


def test_spurious_resonance_is_flagged():
    s11 = 0.5 * (response(F, 2.45, 20.0, 1.0) + response(F, 2.85, 20.0, 1.0))
    m = compute_metrics(F, s11, Spec(freq_ghz=2.45, s11_max_db=-6.0), engine="fake")
    assert m.spurious_resonances


def test_verdict_pass_and_fail_are_honest():
    spec = Spec(freq_ghz=2.45)
    good = response(F, 2.45, 10.0, 1.0)
    v = evaluate(spec, compute_metrics(F, good, spec, engine="hfss"), F, good, simulated=True)
    assert v.passed and v.simulated
    off = response(F, 2.30, 10.0, 1.0)
    v2 = evaluate(spec, compute_metrics(F, off, spec, engine="fake"), F, off, simulated=False)
    assert not v2.passed
    assert "NOT a simulation" in v2.suggestions[0]
    assert any("lengthen" in s or "shorten" in s for s in v2.suggestions)


def test_band_and_gain_checks():
    spec = Spec(freq_ghz=2.45, bandwidth_mhz=400.0, gain_min_dbi=2.0)
    s11 = response(F, 2.45, 25.0, 1.0)  # narrow
    v = evaluate(spec, compute_metrics(F, s11, spec, engine="hfss"), F, s11, simulated=True)
    names = {c.name: c.passed for c in v.checks}
    assert names["s11_over_band"] is False
    assert names["gain"] is False  # no far-field data is a failure, not a pass


def test_touchstone_round_trip(tmp_path):
    s11 = response(F, 2.45, 10.0, 1.3)
    p = tmp_path / "x.s1p"
    write_touchstone(p, F, s11)
    f2, s2 = read_touchstone(p)
    assert np.allclose(f2, F) and np.allclose(s2, s11)


@pytest.mark.parametrize(
    "fmt,line",
    [("MA", "2.4 0.5 90"), ("DB", "2.4 -6.0206 90")],
)
def test_touchstone_ma_and_db(tmp_path, fmt, line):
    p = tmp_path / "y.s1p"
    p.write_text(f"! c\n# GHz S {fmt} R 50\n{line}\n2.5 0.5 0\n")
    f, s = read_touchstone(p)
    assert f[0] == pytest.approx(2.4)
    assert s[0] == pytest.approx(0.5j, abs=1e-4)


def test_bad_sparams(tmp_path):
    with pytest.raises(AntennaError):
        compute_metrics(F[:2], np.zeros(2, complex), Spec(freq_ghz=2.45), engine="x")
    p = tmp_path / "e.s1p"
    p.write_text("# GHz S RI R 50\n")
    with pytest.raises(AntennaError):
        read_touchstone(p)


def _step(i, scale, match, f0, g):
    return Step(i, "j", scale, match, f0, -10.0, g, False, None)


def test_next_knobs_corrects_frequency_and_probes_match():
    s, m = next_knobs([_step(1, 1.0, 1.0, 2.35, 0.3)], 2.45)
    assert s == pytest.approx(2.35 / 2.45)  # resonance low -> shrink
    assert m > 1.0  # first matching move is a probe


def test_next_knobs_newton_step_on_match():
    hist = [_step(1, 1.0, 1.0, 2.45, 0.3), _step(2, 1.0, 1.15, 2.45, 0.1)]
    _, m = next_knobs(hist, 2.45)
    # gamma falls 0.2 per 0.15 of match -> zero crossing near 1.225
    assert m == pytest.approx(1.225, abs=0.01)


def test_next_knobs_respects_limits_and_leaves_good_match_alone():
    s, m = next_knobs([_step(1, 2.9, 1.0, 9.0, 0.01)], 2.45)
    assert s <= 3.0 and m == 1.0
