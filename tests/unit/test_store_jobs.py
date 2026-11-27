import os
import threading

import pytest

from antenna_cli import kb
from antenna_cli.design import save_design, submit
from antenna_cli.errors import AntennaError
from antenna_cli.families import get_family
from antenna_cli.jobs import WorkerLock, pid_alive, run_worker, wait_for_job
from antenna_cli.schemas import JobState, Spec
from antenna_cli.store import Store

FR4 = kb.get_substrate("fr4").to_substrate()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "home")


@pytest.fixture
def design():
    return get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)


def test_jobs_run_one_at_a_time_in_submission_order(store, design):
    ids = [submit(store, design, engine="fake") for _ in range(3)]
    assert [store.get_job(i)["state"] for i in ids] == ["queued"] * 3
    assert run_worker(store, once=True) == 3
    jobs = [store.get_job(i) for i in ids]
    assert all(j["state"] == "done" for j in jobs)
    starts = [j["started"] for j in jobs]
    finishes = [j["finished"] for j in jobs]
    assert starts == sorted(starts)
    assert all(finishes[k] <= starts[k + 1] for k in range(2))  # never overlapping


def test_cancel_queued_job(store, design):
    a, b = submit(store, design, engine="fake"), submit(store, design, engine="fake")
    store.request_cancel(a)
    run_worker(store, once=True)
    assert store.get_job(a)["state"] == "cancelled"
    assert store.get_job(b)["state"] == "done"


def test_cancel_running_job_is_honoured_between_phases(store, design, monkeypatch):
    job_id = submit(store, design, engine="fake")
    from antenna_cli.engine import fake

    orig = fake.FakeEngine.solve

    def slow(self, *a, **kw):
        store.request_cancel(job_id)  # user cancels while it runs
        return orig(self, *a, **kw)

    monkeypatch.setattr(fake.FakeEngine, "solve", slow)
    run_worker(store, once=True)
    assert store.get_job(job_id)["state"] == "cancelled"


def test_failed_engine_is_recorded_and_worker_continues(store, design, monkeypatch):
    bad = submit(store, design, engine="fake")
    good = submit(store, design, engine="fake")
    from antenna_cli.engine import fake

    orig = fake.FakeEngine.solve
    calls = {"n": 0}

    def flaky(self, *a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return orig(self, *a, **kw)

    monkeypatch.setattr(fake.FakeEngine, "solve", flaky)
    run_worker(store, once=True)
    assert store.get_job(bad)["state"] == "failed"
    assert store.get_job(bad)["error"]["subcode"] == "UNEXPECTED"
    assert store.get_job(good)["state"] == "done"


def test_crash_recovery_marks_orphaned_running_jobs_failed(store, design):
    job_id = submit(store, design, engine="fake")
    store.claim_next(pid=999_999_9)  # a worker that no longer exists
    assert store.recover_interrupted(pid_alive) == [job_id]
    assert store.get_job(job_id)["error"]["subcode"] == "INTERRUPTED"


def test_worker_lock_is_exclusive_and_stale_locks_are_reclaimed(store):
    a = WorkerLock(store)
    assert a.acquire()
    assert not WorkerLock(store).acquire()
    a.release()
    (store.home / "worker.lock").write_text("9999999")
    b = WorkerLock(store)
    assert b.acquire()
    b.release()
    assert run_worker(store, once=True) == 0


def test_concurrent_submissions_get_unique_ids(store, design):
    ids: list[str] = []
    lock = threading.Lock()

    def go():
        j = submit(store, design, engine="fake")
        with lock:
            ids.append(j)

    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(ids)) == 8
    run_worker(store, once=True)
    assert all(store.get_job(i)["state"] == "done" for i in ids)


@pytest.mark.parametrize("bad", ["..", "../x", "a/b", "C:\\x", "", "x y"])
def test_run_dir_rejects_traversal(store, bad):
    with pytest.raises(AntennaError) as e:
        store.run_dir_for(bad)
    assert e.value.subcode in {"BAD_RUN_ID", "PATH_ESCAPE"}


def test_wait_for_job_runs_the_queue_in_process(store, design):
    job = wait_for_job(store, submit(store, design, engine="fake"))
    assert job["state"] == JobState.DONE.value
    run = store.get_run(job["id"])
    assert run["engine"] == "fake" and run["simulated"] is False


def test_unknown_engine_fails_the_job(store, design):
    job = wait_for_job(store, submit(store, design, engine="nope"))
    assert job["state"] == "failed" and job["error"]["subcode"] == "UNKNOWN_ENGINE"


def test_history_filters(store, design):
    for _ in range(2):
        wait_for_job(store, submit(store, design, engine="fake"))
    assert len(store.list_runs(family="patch-rect")) == 2
    assert store.list_runs(family="slot") == []
    assert len(store.list_runs(target_ghz=2.4, tol_pct=10)) == 2
    assert store.list_runs(passed=True) == []  # untuned fake runs miss the 4 % hidden shift


def test_pid_alive_for_self():
    assert pid_alive(os.getpid())
    assert not pid_alive(0)


def test_save_design_round_trip(tmp_path, design):
    from antenna_cli.design import load_design

    p = tmp_path / "d.json"
    save_design(design, p)
    assert load_design(p) == design
    with pytest.raises(AntennaError) as e:
        load_design(tmp_path / "missing.json")
    assert e.value.code == 5
    (tmp_path / "bad.json").write_text("{}")
    with pytest.raises(AntennaError):
        load_design(tmp_path / "bad.json")
