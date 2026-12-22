"""Convergence gate on recorded HFSS curves, and the 1 mm `lab` fab class."""

import pytest
from shapely.geometry import box

from antenna_cli.analysis import compute_metrics, evaluate
from antenna_cli.analysis.metrics import MAX_DELTA_S_FINE
from antenna_cli.drc import check_design
from antenna_cli.families.base import make_design
from antenna_cli.kb import get_substrate
from antenna_cli.schemas import FAB_RULES, FabClass, Spec
from hfss_data import curve, meta

CONVERGED = "patch_shorted_fine_converged"


def _verdict(delta_s, **kw):
    spec = Spec(freq_ghz=2.45)
    f, s11 = curve(CONVERGED)
    m = compute_metrics(f, s11, spec, engine="hfss", delta_s=delta_s)
    return evaluate(spec, m, f, s11, simulated=True, **kw)


def test_recorded_converged_solve_passes():
    v = _verdict(meta(CONVERGED)["converged_delta_s"])
    assert v.passed, [c for c in v.checks if not c.passed]
    assert next(c for c in v.checks if c.name == "converged").passed


def test_recorded_unconverged_solve_cannot_pass():
    """A real tune iteration that hit -35 dB at 2.45 GHz on a mesh with delta-S 0.089."""
    spec = Spec(freq_ghz=2.45)
    f, s11 = curve("patch_rect_tuned_unconverged")
    ds = meta("patch_rect_tuned_unconverged")["converged_delta_s"]
    v = evaluate(
        spec, compute_metrics(f, s11, spec, engine="hfss", delta_s=ds), f, s11, simulated=True
    )
    assert not v.passed
    failed = {c.name for c in v.checks if not c.passed}
    assert failed == {"converged"}  # the S11 numbers alone would have passed
    assert any("did not converge" in s for s in v.suggestions)


def test_fine_threshold_is_stricter():
    assert _verdict(0.02).passed
    assert _verdict(0.02, max_delta_s=MAX_DELTA_S_FINE).passed is False


def test_missing_delta_s_is_flagged_not_failed():
    v = _verdict(None)
    assert v.passed
    assert not any(c.name == "converged" for c in v.checks)
    assert any("unverified" in s for s in v.suggestions)


def test_lab_class_is_one_millimetre():
    assert FAB_RULES[FabClass.LAB] == (1.0, 1.0)


def _two_strips(gap_mm: float, fab: FabClass):
    sub = get_substrate("fr4").to_substrate()
    spec = Spec(freq_ghz=2.45, fab_class=fab, size_mm=(30.0, 20.0))
    # one connected piece: two 3 mm bars joined by a 3 mm bridge, leaving a slot of `gap_mm`
    top = (
        box(2, 2, 5, 18).union(box(5 + gap_mm, 2, 8 + gap_mm, 18)).union(box(2, 15, 8 + gap_mm, 18))
    )
    top = top.union(box(2.0, 0.0, 5.0, 2.0))  # reaches the port at the board edge
    return make_design(
        name="slot",
        family="monopole-meander",
        spec=spec,
        substrate=sub,
        board=(30.0, 20.0),
        top=top,
        bottom=box(0, 0, 30, 4),
        feed_x=3.5,
        feed_w=3.0,
        params={},
        notes=[],
    )


@pytest.mark.parametrize(
    "gap,ok", [(0.5, False), (0.9, False), (0.99, False), (1.0, True), (1.5, True)]
)
def test_lab_class_enforces_one_mm_slot(gap, ok):
    """A slot exactly at the minimum is legal (regression: it used to be flagged)."""
    result = check_design(_two_strips(gap, FabClass.LAB))
    flagged = any("gaps narrower" in v for v in result["violations"])
    assert flagged is (not ok)


def test_standard_class_accepts_the_half_mm_slot():
    result = check_design(_two_strips(0.5, FabClass.STANDARD))
    assert not any("gaps narrower" in v for v in result["violations"])
