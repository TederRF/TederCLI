"""Process-isolated HFSS solves: timeout, cancel, crash, ownership. No AEDT needed."""

import json
import subprocess
import sys
import time

import numpy as np
import pytest

from antenna_cli import kb, service
from antenna_cli.engine import aedt_session as sess
from antenna_cli.engine import hfss as eng
from antenna_cli.engine.base import Cancelled, SolveResult
from antenna_cli.errors import AntennaError
from antenna_cli.families import get_family
from antenna_cli.schemas import Spec
from antenna_cli.store import Store

FR4 = kb.get_substrate("fr4").to_substrate()


@pytest.fixture
def design():
    return get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)


def engine_with(script: str, **kw):
    e = eng.HfssEngine(isolate=True, **kw)
    e.runner_command = lambda run_dir, farfield, fine: [sys.executable, "-c", script, str(run_dir)]
    return e


def run(e, design, tmp_path, cancel=lambda: False):
    lines = []
    try:
        return e.solve(design, tmp_path, farfield=False, cancel=cancel, log=lines.append), lines
    finally:
        run.lines = lines


def test_result_round_trip(design, tmp_path):
    f = np.linspace(2, 3, 5)
    res = SolveResult(freq_ghz=f, s11=0.1 + 0.2j * f, mesh_elements=10, delta_s=0.01, notes=["x"])
    back = eng.result_from_json(json.loads(json.dumps(eng.result_to_json(res))))
    assert np.allclose(back.s11, res.s11) and back.mesh_elements == 10 and back.notes == ["x"]


def test_successful_runner_result_is_collected_and_log_forwarded(design, tmp_path):
    res = SolveResult(freq_ghz=np.linspace(2, 3, 3), s11=np.array([0.5, 0.01, 0.5], complex))
    payload = json.dumps(eng.result_to_json(res))
    script = (
        "import sys,pathlib;d=pathlib.Path(sys.argv[1]);print('hello from runner',flush=True);"
        f"(d/'{eng.RESULT_FILE}').write_text({payload!r})"
    )
    out, lines = run(
        engine_with(script + ";import os;open('cwd.txt','w').write(os.getcwd())"), design, tmp_path
    )
    assert out.freq_ghz.size == 3
    assert (tmp_path / "cwd.txt").exists()  # runner (and so AEDT's batch.log) lives in the run dir
    assert any("hello from runner" in ln for ln in lines)
    assert (tmp_path / "design.json").exists()  # runner input was written


def test_handled_runner_error_keeps_its_subcode(design, tmp_path):
    err = {
        "message": "mesh too big",
        "exit_code": 4,
        "subcode": "STUDENT_MESH_LIMIT",
        "details": {},
    }
    script = f"import sys,pathlib;(pathlib.Path(sys.argv[1])/'{eng.ERROR_FILE}').write_text({json.dumps(err)!r});sys.exit(4)"
    with pytest.raises(AntennaError) as e:
        run(engine_with(script), design, tmp_path)
    assert e.value.subcode == "STUDENT_MESH_LIMIT" and e.value.code == 4


def test_crash_without_result_is_classified_from_the_log(design, tmp_path):
    script = "print('FlexNet Licensing error:-5,357. No such feature exists'); raise SystemExit(3)"
    with pytest.raises(AntennaError) as e:
        run(engine_with(script), design, tmp_path)
    assert e.value.subcode == "STUDENT_LICENSE"


def test_timeout_stops_the_runner(design, tmp_path, monkeypatch):
    monkeypatch.setattr(eng, "POLL_S", 0.05)
    script = "import time; time.sleep(60)"
    t0 = time.time()
    with pytest.raises(AntennaError) as e:
        run(engine_with(script, timeout_s=0.5), design, tmp_path)
    assert e.value.subcode == "SOLVE_TIMEOUT"
    assert time.time() - t0 < 20


def test_cancel_stops_the_runner(design, tmp_path, monkeypatch):
    monkeypatch.setattr(eng, "POLL_S", 0.05)
    script = "import time; time.sleep(60)"
    started = time.time()
    with pytest.raises(Cancelled):
        run(engine_with(script), design, tmp_path, cancel=lambda: time.time() - started > 0.3)
    assert any("cancel requested" in ln for ln in run.lines)


def test_mesh_budget_is_checked_before_spawning(design, tmp_path):
    from antenna_cli.profile import SolverProfile

    e = engine_with("raise SystemExit('must not run')")
    e.profile = SolverProfile(name="tiny", max_volume_elements=10, max_surface_elements=10)
    with pytest.raises(AntennaError) as err:
        run(e, design, tmp_path)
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


def test_stop_owned_session_never_kills_a_reused_non_aedt_pid(tmp_path, monkeypatch):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        sess.record_owned_session(tmp_path, aedt_pid=child.pid, port=50051, runner_pid=999_999_9)
        monkeypatch.setattr(sess, "discover_sessions", lambda: [])  # pid is not an AEDT process
        assert sess.stop_owned_session(tmp_path)["stopped"] == []
        assert child.poll() is None
        monkeypatch.setattr(sess, "discover_sessions", lambda: [{"pid": child.pid}])
        assert sess.stop_owned_session(tmp_path)["stopped"] == [{"aedt_pid": child.pid}]
        child.wait(timeout=10)
    finally:
        if child.poll() is None:
            child.kill()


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


def test_configure_pyaedt_when_available():
    pytest.importorskip("ansys.aedt.core")
    applied = sess.configure_pyaedt()
    from ansys.aedt.core import settings

    assert applied["release_on_exception"] and settings.release_on_exception is False
    if sys.platform == "win32":
        assert applied["fast_process_lookup"]


def test_cleanup_only_targets_owned_sessions(tmp_path, monkeypatch):
    store = Store(tmp_path / "home")
    owned_run = store.runs_root / "20260101-000000-aaaaaa"
    owned_run.mkdir(parents=True)
    sess.record_owned_session(owned_run, aedt_pid=111, port=50051, runner_pid=1)
    sessions = [{"pid": 111, "name": "ansysedtsv.exe"}, {"pid": 222, "name": "ansysedtsv.exe"}]
    monkeypatch.setattr(sess, "discover_sessions", lambda: [dict(s) for s in sessions])
    killed = []
    monkeypatch.setattr(sess, "kill_tree", lambda pid, timeout=15.0: killed.append(pid) or True)
    dry = service.hfss_cleanup(store)
    assert dry["dry_run"] and [s["pid"] for s in dry["would_stop"]] == [111]
    assert killed == []
    real = service.hfss_cleanup(store, yes=True)
    assert killed == [111] and [s["pid"] for s in real["stopped"]] == [111]
    killed.clear()
    service.hfss_cleanup(store, yes=True, all_sessions=True)
    assert killed == [111, 222]
    listed = service.hfss_sessions(store)
    assert {s["pid"]: s["owned_by_run"] for s in listed["sessions"]} == {
        111: owned_run.name,
        222: None,
    }


def test_worker_recovery_stops_orphaned_owned_session(tmp_path, monkeypatch):
    from antenna_cli.design import submit
    from antenna_cli.jobs import run_worker

    store = Store(tmp_path / "home")
    d = get_family("slot").build(Spec(freq_ghz=2.45), FR4)
    job = submit(store, d, engine="fake")
    store.claim_next(pid=999_999_9)  # worker died mid-job
    sess.record_owned_session(store.run_dir_for(job), aedt_pid=4242, port=1, runner_pid=999_999_8)
    calls = []
    monkeypatch.setattr(
        sess,
        "stop_owned_session",
        lambda rd: calls.append(rd.name) or {"stopped": [{"aedt_pid": 4242}]},
    )
    run_worker(store, once=True)
    assert calls == [job]
    assert any("recovery stopped" in ln for ln in store.read_log(job))
