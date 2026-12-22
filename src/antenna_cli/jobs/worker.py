"""Single-worker job runner with a lock file and crash recovery."""

from __future__ import annotations

import contextlib
import csv
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from .._proc import cli_cmd
from ..analysis.metrics import (
    MAX_DELTA_S_COARSE,
    MAX_DELTA_S_FINE,
    compute_metrics,
    evaluate,
    s11_db,
    write_touchstone,
)
from ..analysis.nport import nport_metrics
from ..engine import Cancelled, get_engine
from ..errors import AntennaError, ExitCode
from ..manifest import write_input_manifest, write_manifest
from ..profile import resolve_profile
from ..schemas import Design, JobState
from ..store import Store
from ..validation import build_report, write_report

IDLE_TIMEOUT_S = 10.0
POLL_S = 0.2


def pid_alive(pid: int) -> bool:
    """Process liveness check that never signals the process (os.kill(pid, 0) would kill it on Windows)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class WorkerLock:
    """Exclusive worker lock stored in the antenna home. Stale locks are reclaimed."""

    def __init__(self, store: Store) -> None:
        self.path = store.home / "worker.lock"
        self.held = False

    def acquire(self) -> bool:
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    pid = int(self.path.read_text().strip() or 0)
                except (ValueError, OSError):
                    pid = 0
                if pid and pid_alive(pid):
                    return False
                with contextlib.suppress(OSError):
                    self.path.unlink()
                continue
            with os.fdopen(fd, "w") as fh:
                fh.write(str(os.getpid()))
            self.held = True
            return True
        return False

    def release(self) -> None:
        if self.held:
            with contextlib.suppress(OSError):
                self.path.unlink()
            self.held = False

    def __enter__(self) -> WorkerLock:
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


def worker_active(store: Store) -> bool:
    path = store.home / "worker.lock"
    try:
        return pid_alive(int(path.read_text().strip()))
    except (OSError, ValueError):
        return False


def write_run_files(
    run_dir: Path, design: Design, freq: Any, s11: Any, metrics: Any, verdict: Any
) -> None:
    db = s11_db(s11)
    with (run_dir / "s11.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["freq_ghz", "s11_db", "s11_re", "s11_im"])
        for f, d, z in zip(freq, db, s11, strict=True):
            w.writerow([f"{f:.9g}", f"{d:.6g}", f"{z.real:.9g}", f"{z.imag:.9g}"])
    write_touchstone(run_dir / "results.s1p", freq, s11)
    (run_dir / "metrics.json").write_text(metrics.model_dump_json(indent=2), encoding="utf-8")
    (run_dir / "verdict.json").write_text(verdict.model_dump_json(indent=2), encoding="utf-8")


def estimate_mesh_value(design: Design, profile: Any) -> int:
    from ..mesh import estimate_mesh

    return estimate_mesh(design, profile).volume_elements


def _read_options(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "options.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def process_job(store: Store, job: dict[str, Any]) -> JobState:
    """Run one claimed job to completion and record the outcome."""
    job_id = job["id"]
    run_dir = Path(job["run_dir"])

    def log(line: str) -> None:
        store.append_log(job_id, line)

    def cancel() -> bool:
        return store.cancel_requested(job_id)

    started = time.time()
    try:
        design = Design.model_validate_json((run_dir / "design.json").read_text(encoding="utf-8"))
        engine = get_engine(job["engine"])
        profile = getattr(engine, "profile", None) or resolve_profile()
        options = _read_options(run_dir)
        fine = bool(options.get("fine", False))
        request = {
            "command": "sim",
            "job_id": job_id,
            "engine": job["engine"],
            "farfield": bool(job["farfield"]),
            "fine": fine,
            "session": job.get("session"),
        }
        log(f"start: {design.name} on engine {engine.name}")
        write_input_manifest(
            run_dir,
            run_id=job_id,
            design=design,
            request=request,
            profile=profile,
            engine=engine.name,
        )
        result = engine.solve(
            design,
            run_dir,
            farfield=job["farfield"],
            fine=fine,
            cancel=cancel,
            log=log,
        )
        metrics = compute_metrics(
            result.freq_ghz,
            result.s11,
            design.spec,
            engine=engine.name,
            mesh_elements=result.mesh_elements,
            delta_s=result.delta_s,
            gain_dbi=result.gain_dbi,
            efficiency=result.efficiency,
            axial_ratio_db=result.axial_ratio_db,
            directivity_dbi=result.directivity_dbi,
            realized_gain_dbi=result.realized_gain_dbi,
            total_efficiency=result.total_efficiency,
            front_to_back_db=result.front_to_back_db,
            hpbw_e_deg=result.hpbw_e_deg,
            hpbw_h_deg=result.hpbw_h_deg,
            isolation_db=(
                nport_metrics(result.freq_ghz, result.s_matrix, design.spec.band_ghz())[
                    "isolation_db"
                ]
                if result.s_matrix is not None
                else None
            ),
        )
        verdict = evaluate(
            design.spec,
            metrics,
            result.freq_ghz,
            result.s11,
            simulated=engine.simulated,
            max_delta_s=MAX_DELTA_S_FINE if fine else MAX_DELTA_S_COARSE,
        )
        write_run_files(run_dir, design, result.freq_ghz, result.s11, metrics, verdict)
        if result.farfield:
            (run_dir / "farfield.json").write_text(json.dumps(result.farfield), encoding="utf-8")
        report = build_report(
            run_id=job_id,
            design=design,
            metrics=metrics,
            verdict=verdict,
            freq_ghz=result.freq_ghz,
            s11=result.s11,
            profile=profile,
            fine=fine,
            farfield=bool(job["farfield"]),
        )
        write_report(run_dir, report)
        write_manifest(
            run_dir,
            run_id=job_id,
            design=design,
            request=request,
            profile=profile,
            engine=engine.name,
            mesh={
                "estimated": estimate_mesh_value(design, profile),
                "actual": metrics.mesh_elements,
                "delta_s": metrics.converged_delta_s,
                "delta_s_target": MAX_DELTA_S_FINE if fine else MAX_DELTA_S_COARSE,
            },
            timing={"solve_s": round(time.time() - started, 3)},
            validation=report,
        )
        store.insert_run(
            {
                "id": job_id,
                "family": design.family,
                "name": design.name,
                "freq_ghz": design.spec.freq_ghz,
                "substrate": design.substrate.id,
                "engine": engine.name,
                "simulated": int(engine.simulated),
                "f0_ghz": metrics.f0_ghz,
                "s11_at_f0_db": metrics.s11_at_f0_db,
                "bandwidth_mhz": metrics.bandwidth_mhz,
                "gain_dbi": metrics.gain_dbi,
                "passed": int(verdict.passed),
                "created": time.time(),
                "session": job.get("session"),
                "params_json": json.dumps(design.params, default=str),
                "metrics_json": metrics.model_dump_json(),
                "validation_json": report.model_dump_json(),
            }
        )
        log(
            f"done: f0={metrics.f0_ghz:.4f} GHz, S11={metrics.s11_at_f0_db:.2f} dB, "
            f"passed={verdict.passed}, validation={report.overall}"
        )
        store.finish_job(job_id, JobState.DONE)
        return JobState.DONE
    except Cancelled:
        log("cancelled")
        store.finish_job(job_id, JobState.CANCELLED, {"message": "cancelled by request"})
        return JobState.CANCELLED
    except AntennaError as exc:
        log(f"failed: {exc.subcode}: {exc.message}")
        store.finish_job(job_id, JobState.FAILED, exc.to_dict()["error"])
        return JobState.FAILED
    except Exception as exc:  # the worker must survive any single job
        log(f"failed: unexpected {type(exc).__name__}: {exc}")
        store.finish_job(
            job_id,
            JobState.FAILED,
            {
                "message": f"{type(exc).__name__}: {exc}",
                "subcode": "UNEXPECTED",
                "exit_code": int(ExitCode.SOLVER_ERROR),
            },
        )
        return JobState.FAILED


def run_worker(store: Store, *, idle_timeout: float = IDLE_TIMEOUT_S, once: bool = False) -> int:
    """Process queued jobs one at a time. Returns the number processed (0 if lock is held)."""
    done = 0
    with WorkerLock(store) as lock:
        if not lock.held and not lock.acquire():
            return 0
        for job_id in store.recover_interrupted(pid_alive):
            # A dead worker may have left its own HFSS runner and AEDT session behind.
            from ..engine.aedt_session import stop_owned_session

            stopped = stop_owned_session(store.run_dir_for(job_id))
            if stopped["stopped"]:
                store.append_log(
                    job_id, f"recovery stopped orphaned processes: {stopped['stopped']}"
                )
        idle_since = time.time()
        while True:
            job = store.claim_next(os.getpid())
            if job is None:
                if once or time.time() - idle_since > idle_timeout:
                    break
                time.sleep(POLL_S)
                continue
            process_job(store, job)
            done += 1
            idle_since = time.time()
    return done


def spawn_worker(store: Store) -> int | None:
    """Start a detached worker process if none is running. Returns its pid or None."""
    if worker_active(store):
        return None
    cmd = [*cli_cmd(), "--home", str(store.home), "worker"]
    flags = 0
    if os.name == "nt":
        flags = (
            subprocess.DETACHED_PROCESS  # type: ignore[attr-defined,unused-ignore]
            | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined,unused-ignore]
            | subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined,unused-ignore]
        )
    with (store.home / "worker.log").open("ab") as log:
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            cmd,
            stdout=log,
            stderr=log,
            stdin=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
    return proc.pid


def wait_for_job(store: Store, job_id: str, timeout: float = 3600.0) -> dict[str, Any]:
    """Block until the job leaves queued/running. Runs the queue in-process if no worker is active."""
    deadline = time.time() + timeout
    while True:
        job = store.get_job(job_id)
        if job["state"] not in (JobState.QUEUED.value, JobState.RUNNING.value):
            return job
        if time.time() > deadline:
            raise AntennaError(
                f"timed out waiting for job {job_id}",
                code=ExitCode.BUSY_OR_CANCELLED,
                subcode="TIMEOUT",
            )
        if not worker_active(store):
            run_worker(store, once=True)
        else:
            time.sleep(POLL_S)
