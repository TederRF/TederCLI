"""Convergence gate, 1 mm `lab` fab class, and interpreter resolution for packaged builds."""

import numpy as np
import pytest
from shapely.geometry import box

from antenna_cli import _proc
from antenna_cli.analysis import compute_metrics, evaluate
from antenna_cli.analysis.metrics import MAX_DELTA_S_FINE
from antenna_cli.drc import check_design
from antenna_cli.engine.fake import response
from antenna_cli.errors import AntennaError, ExitCode
from antenna_cli.families.base import make_design
from antenna_cli.kb import get_substrate
from antenna_cli.schemas import FAB_RULES, FabClass, Spec

F = np.linspace(2.0, 3.0, 201)


def _verdict(delta_s, *, simulated=True, **kw):
    spec = Spec(freq_ghz=2.45)
    s11 = response(F, 2.45, 10.0, 1.0)
    m = compute_metrics(F, s11, spec, engine="hfss", delta_s=delta_s)
    return evaluate(spec, m, F, s11, simulated=simulated, **kw)


def test_unconverged_solve_cannot_pass():
    v = _verdict(0.065)
    assert not v.passed
    check = next(c for c in v.checks if c.name == "converged")
    assert not check.passed
    assert any("did not converge" in s for s in v.suggestions)


def test_converged_solve_passes():
    v = _verdict(0.02)
    assert v.passed
    assert next(c for c in v.checks if c.name == "converged").passed


def test_fine_threshold_is_stricter():
    assert _verdict(0.02, max_delta_s=MAX_DELTA_S_FINE).passed is False


def test_missing_delta_s_is_flagged_not_failed():
    v = _verdict(None)
    assert v.passed
    assert not any(c.name == "converged" for c in v.checks)
    assert any("unverified" in s for s in v.suggestions)


def test_test_double_is_not_gated():
    v = _verdict(0.5, simulated=False)
    assert not any(c.name == "converged" for c in v.checks)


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


def test_python_override_wins(monkeypatch):
    monkeypatch.setenv("ANTENNA_PYTHON", r"C:\py\python.exe")
    monkeypatch.setattr(_proc.sys, "frozen", True, raising=False)
    assert _proc.python_cmd("m") == [r"C:\py\python.exe", "-m", "m"]


def test_frozen_build_without_override_explains_itself(monkeypatch):
    monkeypatch.delenv("ANTENNA_PYTHON", raising=False)
    monkeypatch.setattr(_proc.sys, "frozen", True, raising=False)
    with pytest.raises(AntennaError) as exc:
        _proc.python_cmd("antenna_cli.engine.hfss_runner")
    assert exc.value.subcode == "PYTHON_RUNTIME_MISSING"
    assert exc.value.code == ExitCode.SOLVER_ERROR
    assert _proc.cli_cmd() == [_proc.sys.executable]


def test_source_install_uses_current_interpreter(monkeypatch):
    monkeypatch.delenv("ANTENNA_PYTHON", raising=False)
    monkeypatch.setattr(_proc.sys, "frozen", False, raising=False)
    assert _proc.python_cmd("m")[:2] == [_proc.sys.executable, "-m"]
    assert _proc.cli_cmd()[-2:] == ["-m", "antenna_cli"]
