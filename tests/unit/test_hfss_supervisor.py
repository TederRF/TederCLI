"""HFSS engine plumbing that needs no AEDT: result transport, mesh guard, error classification
and session ownership records. Real solves are in tests/integration."""

import json
import sys

import numpy as np
import pytest

from antenna_cli import kb
from antenna_cli.engine import aedt_session as sess
from antenna_cli.engine import hfss as eng
from antenna_cli.engine.base import SolveResult
from antenna_cli.errors import AntennaError
from antenna_cli.families import get_family
from antenna_cli.profile import SolverProfile
from antenna_cli.schemas import Spec

FR4 = kb.get_substrate("fr4").to_substrate()


@pytest.fixture
def design():
    return get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)


def test_result_round_trip():
    f = np.linspace(2, 3, 5)
    res = SolveResult(freq_ghz=f, s11=0.1 + 0.2j * f, mesh_elements=10, delta_s=0.01, notes=["x"])
    back = eng.result_from_json(json.loads(json.dumps(eng.result_to_json(res))))
    assert np.allclose(back.s11, res.s11) and back.mesh_elements == 10 and back.notes == ["x"]


def test_mesh_budget_is_checked_before_aedt_starts(design, tmp_path):
    tiny = SolverProfile(name="tiny", max_volume_elements=10, max_surface_elements=10)
    e = eng.HfssEngine(tiny, isolate=True)
    with pytest.raises(AntennaError) as err:
        e.solve(design, tmp_path, farfield=False, cancel=lambda: False, log=lambda _m: None)
    assert err.value.subcode == "STUDENT_MESH_LIMIT"
    assert not (tmp_path / eng.RUNNER_LOG).exists()


@pytest.mark.parametrize(
    "text,code",
    [
        ("Mesh element count exceeds the Student limit", "STUDENT_MESH_LIMIT"),
        ("FlexNet error -5,357: No such feature exists: hfss_gui", "STUDENT_LICENSE"),
        ("[WinError 127] The specified procedure could not be found", "AEDT_CONNECTION_BROKEN"),
        ("StatusCode.UNAVAILABLE failed to connect", "AEDT_CONNECTION_BROKEN"),
        ("error while writing to file x.prof Is the file or directory read only?", "ONEDRIVE_LOCK"),
        ("something else", "SOLVE_FAILED"),
    ],
)
def test_classify(text, code):
    assert sess.classify(text) == code


def test_owned_session_record_is_atomic_and_tagged(tmp_path):
    sess.record_owned_session(tmp_path, aedt_pid=1, port=2, runner_pid=3)
    assert sess.read_owned_session(tmp_path) == {
        "aedt_pid": 1,
        "port": 2,
        "runner_pid": 3,
        "owner": "antenna-cli",
    }
    (tmp_path / sess.SESSION_FILE).write_text('{"aedt_pid": 5}')
    assert sess.read_owned_session(tmp_path) is None  # not ours
    assert not list(tmp_path.glob("*.tmp"))


def test_discovery_parsers():
    assert sess._grpc_port_from_cmdline(["x.exe", "-grpcsrv", "127.0.0.1:50052"]) == 50052
    assert sess._grpc_port_from_cmdline(["x.exe", "-ng"]) is None
    assert isinstance(sess.discover_sessions(), list)


def test_sweep_range_uses_spec_or_wide_scan_override(design):
    assert eng.sweep_range(design) == design.spec.sweep_ghz()
    scan = design.model_copy(update={"params": {**design.params, "sweep_ghz": [0.98, 6.125]}})
    assert eng.sweep_range(scan) == (0.98, 6.125)
    bad = design.model_copy(update={"params": {**design.params, "sweep_ghz": [3.0, 1.0]}})
    with pytest.raises(AntennaError) as err:
        eng.sweep_range(bad)
    assert err.value.subcode == "BAD_SWEEP"


def test_configure_pyaedt():
    pytest.importorskip("ansys.aedt.core")
    applied = sess.configure_pyaedt()
    from ansys.aedt.core import settings

    assert applied["release_on_exception"] and settings.release_on_exception is False
    if sys.platform == "win32":
        assert applied["fast_process_lookup"]
