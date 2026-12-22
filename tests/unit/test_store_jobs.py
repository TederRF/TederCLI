"""Job store and queue behaviour that needs no solve. Solving jobs are tested against real HFSS
in tests/integration/test_hfss_pipeline.py."""

import os
import threading

import pytest

from antenna_cli import kb
from antenna_cli.design import save_design, submit
from antenna_cli.errors import AntennaError
from antenna_cli.families import get_family
from antenna_cli.jobs import WorkerLock, pid_alive, run_worker, wait_for_job
from antenna_cli.schemas import Spec
from antenna_cli.store import Store

FR4 = kb.get_substrate("fr4").to_substrate()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "home")


@pytest.fixture
def design():
    return get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)


def test_submitted_jobs_queue_in_order(store, design):
    ids = [submit(store, design, engine="hfss") for _ in range(3)]
    assert [store.get_job(i)["state"] for i in ids] == ["queued"] * 3
    assert [j["id"] for j in store.list_jobs()] == ids[::-1]  # newest first, ties by insertion


def test_cancelling_a_queued_job_never_starts_it(store, design):
    job = submit(store, design, engine="hfss")
    store.request_cancel(job)
    run_worker(store, once=True)  # no solve starts: the cancelled job is skipped
    assert store.get_job(job)["state"] == "cancelled"
    assert not (store.run_dir_for(job) / "hfss_runner.log").exists()


def test_crash_recovery_marks_orphaned_running_jobs_failed(store, design):
    job_id = submit(store, design, engine="hfss")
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
        j = submit(store, design, engine="hfss")
        with lock:
            ids.append(j)

    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(ids)) == 8


def test_request_id_is_idempotent(store, design):
    a = submit(store, design, engine="hfss", request_id="req-1")
    assert submit(store, design, engine="hfss", request_id="req-1") == a


@pytest.mark.parametrize("bad", ["..", "../x", "a/b", "C:\\x", "", "x y"])
def test_run_dir_rejects_traversal(store, bad):
    with pytest.raises(AntennaError) as e:
        store.run_dir_for(bad)
    assert e.value.subcode in {"BAD_RUN_ID", "PATH_ESCAPE"}


def test_unknown_engine_fails_the_job(store, design):
    job = wait_for_job(store, submit(store, design, engine="nope"))
    assert job["state"] == "failed" and job["error"]["subcode"] == "UNKNOWN_ENGINE"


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
