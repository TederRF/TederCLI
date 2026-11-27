"""HFSS engine tests with PyAEDT mocked. Real solves live in tests/integration (marker `hfss`)."""

import sys
import types
from unittest import mock

import numpy as np
import pytest

from antenna_cli import kb
from antenna_cli.engine import hfss as eng
from antenna_cli.errors import AntennaError
from antenna_cli.families import get_family
from antenna_cli.profile import STUDENT, SolverProfile
from antenna_cli.schemas import Spec

FR4 = kb.get_substrate("fr4").to_substrate()


class FakeSolution:
    def __init__(self, freq, s11):
        self.f, self.s = freq, s11

    def get_expression_data(self, expression, formula):
        return (list(self.f), list(self.s.real if expression.startswith("re") else self.s.imag))


def fake_pyaedt(monkeypatch, *, solve_ok=True, errors=()):
    calls = {}
    hfss = mock.MagicMock()
    hfss.validate_full_design.return_value = (["ok"], True)
    hfss.analyze_setup.return_value = solve_ok
    hfss.logger.error_messages = list(errors)
    f = np.linspace(1.47, 3.43, 281)
    hfss.post.get_solution_data.return_value = FakeSolution(f, 0.2 * np.exp(1j * f))
    hfss.materials.exists_material.return_value = False

    def ctor(**kw):
        calls["kwargs"] = kw
        return hfss

    core = types.ModuleType("ansys.aedt.core")
    core.Hfss = ctor
    core.settings = types.SimpleNamespace(grpc_secure_mode=True)
    for name, mod in (
        ("ansys", types.ModuleType("ansys")),
        ("ansys.aedt", types.ModuleType("ansys.aedt")),
        ("ansys.aedt.core", core),
    ):
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr(eng.sess, "discover_sessions", lambda: [])
    monkeypatch.delenv("ANTENNA_AEDT_PID", raising=False)
    return hfss, calls, core


@pytest.fixture
def design():
    return get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)


def solve(design, tmp_path, **kw):
    # In-process: PyAEDT is mocked via sys.modules, which a child process would not see.
    return eng.HfssEngine(isolate=False).solve(
        design,
        tmp_path,
        farfield=kw.pop("farfield", False),
        cancel=lambda: False,
        log=lambda _: None,
        **kw,
    )


def test_mandatory_student_flags_are_passed(monkeypatch, tmp_path, design):
    hfss, calls, core = fake_pyaedt(monkeypatch)
    res = solve(design, tmp_path)
    kw = calls["kwargs"]
    assert kw["version"] == "2025.2" and kw["student_version"] is True and kw["remove_lock"] is True
    assert core.settings.grpc_secure_mode is False
    assert kw["non_graphical"] is True and kw["new_desktop"] is True
    assert str(tmp_path) in kw["project"]  # isolated per-job project
    hfss.analyze_setup.assert_called_once()
    assert hfss.analyze_setup.call_args.kwargs["cores"] == STUDENT.cores
    assert hfss.analyze_setup.call_args.kwargs["tasks"] == 1
    hfss.release_desktop.assert_called_once_with(close_projects=True, close_desktop=True)
    assert res.freq_ghz.size == 281 and np.iscomplexobj(res.s11)


def test_port_integration_line_runs_from_h_to_ground(monkeypatch, tmp_path, design):
    hfss, _, _ = fake_pyaedt(monkeypatch)
    solve(design, tmp_path)
    line = hfss.lumped_port.call_args.kwargs["integration_line"]
    h = design.substrate.h_mm
    assert line == [[design.port.x_mm, 0.0, h], [design.port.x_mm, 0.0, 0.0]]
    assert hfss.lumped_port.call_args.kwargs["impedance"] == 50


def test_fine_mesh_uses_strict_delta_s(monkeypatch, tmp_path, design):
    hfss, _, _ = fake_pyaedt(monkeypatch)
    setup = hfss.create_setup.return_value
    setup.props = {}
    solve(design, tmp_path, fine=True)
    assert setup.props["MaxDeltaS"] == 0.01


def test_refuses_profile_without_flags(tmp_path, design):
    bad = SolverProfile(name="bad", student_version=False)
    with pytest.raises(AntennaError) as e:
        eng.HfssEngine(bad, isolate=False).solve(
            design, tmp_path, farfield=False, cancel=lambda: False, log=print
        )
    assert e.value.subcode == "PROFILE_FLAGS_MISSING"


def test_never_kills_a_running_session(monkeypatch, tmp_path, design):
    hfss, calls, _ = fake_pyaedt(monkeypatch)
    monkeypatch.setattr(
        eng.sess, "discover_sessions", lambda: [{"name": "ansysedtsv.exe", "pid": 42}]
    )
    with pytest.raises(AntennaError) as e:
        solve(design, tmp_path)
    assert e.value.subcode == "AEDT_RUNNING"
    assert "kwargs" not in calls  # no session was opened


def test_attach_to_existing_session(monkeypatch, tmp_path, design):
    hfss, calls, _ = fake_pyaedt(monkeypatch)
    monkeypatch.setenv("ANTENNA_AEDT_PID", "4242")
    solve(design, tmp_path)
    assert calls["kwargs"]["aedt_process_id"] == 4242 and calls["kwargs"]["new_desktop"] is False
    hfss.release_desktop.assert_called_once_with(close_projects=False, close_desktop=False)


def test_mesh_limit_error_is_mapped(monkeypatch, tmp_path, design):
    fake_pyaedt(
        monkeypatch, solve_ok=False, errors=["Mesh element count exceeds the Student limit"]
    )
    with pytest.raises(AntennaError) as e:
        solve(design, tmp_path)
    assert e.value.subcode == "STUDENT_MESH_LIMIT"


@pytest.mark.parametrize(
    "errors,subcode",
    [
        (["solver stopped unexpectedly"], "SOLVE_FAILED"),
        (["FlexNet Licensing error:-5,357"], "STUDENT_LICENSE"),
        (["[WinError 127] The specified procedure could not be found"], "AEDT_CONNECTION_BROKEN"),
    ],
)
def test_solve_failures_are_classified(monkeypatch, tmp_path, design, errors, subcode):
    hfss, _, _ = fake_pyaedt(monkeypatch, solve_ok=False, errors=errors)
    with pytest.raises(AntennaError) as e:
        solve(design, tmp_path)
    assert e.value.subcode == subcode and e.value.code == 4
    assert (tmp_path / "messages.json").exists()  # AEDT message manager is always saved
    hfss.release_desktop.assert_called_once()


def test_native_aedt_messages_drive_classification(monkeypatch, tmp_path, design):
    hfss, _, _ = fake_pyaedt(monkeypatch, solve_ok=False)
    hfss.odesktop.GetMessages.side_effect = lambda p, d, sev: (
        ["[error] Mesh exceeds the maximum number of elements allowed by the Student license"]
        if sev == 2
        else []
    )
    with pytest.raises(AntennaError) as e:
        solve(design, tmp_path)
    assert e.value.subcode == "STUDENT_MESH_LIMIT"


@pytest.mark.parametrize(
    "msg,subcode",
    [(["geometry overlap"], "VALIDATION_FAILED"), (["port not touching ground"], "PORT_FAILED")],
)
def test_validation_failure(monkeypatch, tmp_path, design, msg, subcode):
    hfss, _, _ = fake_pyaedt(monkeypatch)
    hfss.validate_full_design.return_value = (msg, False)
    with pytest.raises(AntennaError) as e:
        solve(design, tmp_path)
    assert e.value.subcode == subcode
    hfss.analyze_setup.assert_not_called()  # never solve an invalid design
    hfss.release_desktop.assert_called_once()


def test_owned_session_is_recorded_after_launch(monkeypatch, tmp_path, design):
    hfss, _, _ = fake_pyaedt(monkeypatch)
    hfss.desktop_class.aedt_process_id = 4321
    hfss.desktop_class.port = 50999
    solve(design, tmp_path)
    from antenna_cli.engine.aedt_session import read_owned_session

    rec = read_owned_session(tmp_path)
    assert rec["aedt_pid"] == 4321 and rec["port"] == 50999


def test_farfield_failure_never_invents_numbers(monkeypatch, tmp_path, design):
    hfss, _, _ = fake_pyaedt(monkeypatch)
    good = hfss.post.get_solution_data.return_value

    def side(**kw):
        if kw.get("report_category") == "Far Fields":
            raise RuntimeError("no sphere")
        return good

    hfss.post.get_solution_data.side_effect = side
    res = solve(design, tmp_path, farfield=True)
    assert res.gain_dbi is None and res.efficiency is None and res.farfield is None


def test_over_budget_design_is_refused_before_opening_aedt(monkeypatch, tmp_path, design):
    _, calls, _ = fake_pyaedt(monkeypatch)
    e_ = eng.HfssEngine(
        SolverProfile(name="tiny", max_volume_elements=10, max_surface_elements=10), isolate=False
    )
    with pytest.raises(AntennaError) as e:
        e_.solve(design, tmp_path, farfield=False, cancel=lambda: False, log=print)
    assert e.value.subcode == "STUDENT_MESH_LIMIT"
    assert "kwargs" not in calls


def test_run_dir_locks_only(tmp_path):
    (tmp_path / "a.lock").write_text("")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.lock").write_text("")
    assert sorted(eng.remove_run_locks(tmp_path)) == ["a.lock", "b.lock"]


def test_parsers(tmp_path):
    m = tmp_path / "m.mstat"
    m.write_text("Solid | Num Tets\nTotal 22502\n")
    assert eng._parse_mesh_stats(m) == 22502
    # Real HFSS Student 2025 R2 output (from a solve on this machine): the total, not one solid.
    real = tmp_path / "real.mstat"
    real.write_text(
        "HFSS Mesh Statistics\n  Project:           AntennaCLI\n"
        "Total number of mesh elements: 1681\n"
        "          |     Num Tets  | Min edge length  |\n"
        "Substrate |          494  |          1.7172  |\n"
        "   Airbox |         1187  |         2.52028  |\n"
    )
    assert eng._parse_mesh_stats(real) == 1681
    table_only = tmp_path / "t.mstat"
    table_only.write_text("Substrate |  494  |  1.7  |\n   Airbox | 1187  | 2.5 |\n")
    assert eng._parse_mesh_stats(table_only) == 1681
    c = tmp_path / "c.conv"
    c.write_text("Pass | Tets | Delta S\n1 | 4000 | N/A\n2 | 9000 | 0.1203\n8 | 22502 | 0.01481\n")
    assert eng._parse_convergence(c) == pytest.approx(0.01481)
    real = tmp_path / "real.conv"
    real.write_text(
        "Setup : Setup1\nTarget    : 0.03\nCurrent   : 0.0068144\nConverged : Yes\n"
        "Pass Number|Solved Elements|Max Mag. Delta S|\n          1|            664|             N/A|\n"
        "          5|           1399|         0.13699|\n          6|           1681|       0.0068144|\n"
    )
    assert eng._parse_convergence(real) == pytest.approx(0.0068144)


def test_runner_refuses_real_hfss_under_the_test_suite(tmp_path, design):
    """The conftest safety net: the real child process must not launch AEDT during tests."""
    out = eng.HfssEngine(isolate=True, timeout_s=120)
    with pytest.raises(AntennaError) as e:
        out.solve(design, tmp_path, farfield=False, cancel=lambda: False, log=lambda _: None)
    assert e.value.subcode == "HFSS_FORBIDDEN"
    assert eng._parse_mesh_stats(tmp_path / "none") is None
