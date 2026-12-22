"""Metrics, verdicts and Touchstone I/O on recorded HFSS curves; the tuner's knob update."""

import numpy as np
import pytest

from antenna_cli.analysis import compute_metrics, evaluate, read_touchstone, write_touchstone
from antenna_cli.errors import AntennaError
from antenna_cli.schemas import Spec
from antenna_cli.tune.loop import Step, next_knobs
from hfss_data import curve, meta

GOOD = "patch_shorted_fine_converged"
OFF = "patch_rect_off_target"


@pytest.mark.parametrize(
    "name", [GOOD, OFF, "patch_rect_tuned_unconverged", "patch_cp_truncated_fine"]
)
def test_metrics_reproduce_the_recorded_run(name):
    f, s11 = curve(name)
    m = compute_metrics(f, s11, Spec(freq_ghz=2.45), engine="hfss")
    rec = meta(name)
    assert m.f0_ghz == pytest.approx(rec["f0_ghz"], abs=1e-9)
    assert m.s11_at_f0_db == pytest.approx(rec["s11_at_f0_db"], abs=1e-6)
    assert m.bandwidth_mhz == pytest.approx(rec["bandwidth_mhz"], abs=1e-6)


def test_verdict_pass_and_fail_are_honest():
    spec = Spec(freq_ghz=2.45)
    f, good = curve(GOOD)
    v = evaluate(spec, compute_metrics(f, good, spec, engine="hfss"), f, good, simulated=True)
    assert v.passed and v.simulated
    f2, off = curve(OFF)  # real untuned patch: resonance at 2.352 GHz
    v2 = evaluate(spec, compute_metrics(f2, off, spec, engine="hfss"), f2, off, simulated=True)
    assert not v2.passed
    assert {c.name for c in v2.checks if not c.passed} >= {"f0_within_tolerance"}
    assert any("lengthen" in s or "shorten" in s for s in v2.suggestions)


def test_band_and_gain_checks():
    spec = Spec(freq_ghz=2.45, bandwidth_mhz=400.0, gain_min_dbi=2.0)
    f, s11 = curve(GOOD)  # a real narrow-band patch (42 MHz)
    v = evaluate(spec, compute_metrics(f, s11, spec, engine="hfss"), f, s11, simulated=True)
    names = {c.name: c.passed for c in v.checks}
    assert names["s11_over_band"] is False
    assert names["gain"] is False  # no far-field data is a failure, not a pass


def test_circular_polarization_needs_axial_ratio():
    spec = Spec(freq_ghz=2.45, polarization="circular", f0_tol_pct=1.5)
    f, s11 = curve("patch_cp_truncated_fine")
    m = compute_metrics(f, s11, spec, engine="hfss")
    v = evaluate(spec, m, f, s11, simulated=True)
    ar = next(c for c in v.checks if c.name == "axial_ratio")
    assert not ar.passed and "not computed" in str(ar.achieved)
    m2 = compute_metrics(f, s11, spec, engine="hfss", axial_ratio_db=1.8)
    assert next(
        c for c in evaluate(spec, m2, f, s11, simulated=True).checks if c.name == "axial_ratio"
    ).passed


def test_touchstone_round_trip(tmp_path):
    f, s11 = curve(GOOD)
    p = tmp_path / "x.s1p"
    write_touchstone(p, f, s11)
    f2, s2 = read_touchstone(p)
    assert np.allclose(f2, f) and np.allclose(s2, s11)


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
    f, s11 = curve(GOOD)
    with pytest.raises(AntennaError):
        compute_metrics(f[:2], s11[:2], Spec(freq_ghz=2.45), engine="hfss")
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
