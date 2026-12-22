"""Reference benchmark suite: `antenna bench`.

Each case solves the untuned closed-form design of a canonical antenna once and checks the
solver set-up, not the design tool:

* the solve completes and its adaptive mesh converges;
* S11 is passive (|S11| <= 1 everywhere);
* there is a real resonance (minimum S11 at or below -6 dB);
* the resonance lies within the closed-form model's stated accuracy of the target.

A broken set-up (wrong units, a port not touching ground, a missing radiation boundary)
fails these checks by a wide margin. A pass does not prove a design meets a spec; that is
what `tune` and `validate` do.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .analysis.metrics import read_touchstone, s11_db
from .design import create_design, submit
from .errors import AntennaError, invalid
from .jobs import wait_for_job
from .profile import SolverProfile, resolve_profile
from .schemas import Metrics, Spec
from .store import Store, new_id
from .tune.loop import _DesktopReuse

MIN_RESONANCE_DB = -6.0
MAX_DELTA_S = 0.03


@dataclass(frozen=True)
class BenchCase:
    id: str
    family: str
    substrate: str
    freq_ghz: float
    f0_tol_pct: float
    reference: str


CASES: tuple[BenchCase, ...] = (
    BenchCase(
        "patch-fr4-2g45",
        "patch-rect",
        "fr4",
        2.45,
        6.0,
        "Balanis transmission-line patch model (ch. 14); a few percent on thin FR-4",
    ),
    BenchCase(
        "patch-ro4350b-5g8",
        "patch-rect",
        "ro4350b",
        5.8,
        6.0,
        "Balanis transmission-line patch model (ch. 14) on a low-loss laminate",
    ),
    BenchCase(
        "slot-fr4-2g45",
        "slot",
        "fr4",
        2.45,
        12.0,
        "Half-wave slot with eeff = (er+1)/2 (Balanis, slot antennas); coarse model",
    ),
)


def _check(name: str, passed: bool, achieved: str, required: str) -> dict[str, Any]:
    return {"name": name, "passed": bool(passed), "achieved": achieved, "required": required}


def run_case(
    store: Store,
    case: BenchCase,
    *,
    engine: str,
    session: str,
    profile: SolverProfile,
    deadline: float,
) -> dict[str, Any]:
    spec = Spec(freq_ghz=case.freq_ghz, substrate=case.substrate)
    out: dict[str, Any] = {"case": case.id, **asdict(case)}
    try:
        design = create_design(spec, family_id=case.family, profile=profile).design
        job_id = submit(store, design, engine=engine, farfield=False, session=session)
    except AntennaError as exc:
        out.update(passed=False, checks=[_check("built", False, exc.subcode, "design builds")])
        return out
    job = wait_for_job(store, job_id, timeout=max(1.0, deadline - time.time()))
    out["run_id"] = job_id
    if job["state"] != "done":
        err = (job.get("error") or {}).get("message", job["state"])
        out.update(passed=False, checks=[_check("solved", False, err, "solve completes")])
        return out
    run_dir = Path(job["run_dir"])
    metrics = Metrics.model_validate_json((run_dir / "metrics.json").read_text(encoding="utf-8"))
    freq, s11 = read_touchstone(run_dir / "results.s1p")
    simulated = metrics.engine == "hfss"
    err_pct = (metrics.f0_ghz - case.freq_ghz) / case.freq_ghz * 100
    peak = float(np.abs(s11).max())
    checks = [_check("solved", True, "done", "solve completes")]
    ds = metrics.converged_delta_s
    if simulated:
        checks.append(
            _check(
                "converged",
                ds is not None and ds <= MAX_DELTA_S,
                "not reported" if ds is None else f"delta-S {ds:.4f}",
                f"<= {MAX_DELTA_S}",
            )
        )
    checks += [
        _check("passive", peak <= 1.0 + 1e-6, f"max |S11| {peak:.4f}", "<= 1"),
        _check(
            "resonance",
            float(s11_db(s11).min()) <= MIN_RESONANCE_DB,
            f"min S11 {float(s11_db(s11).min()):.2f} dB",
            f"<= {MIN_RESONANCE_DB} dB",
        ),
        _check(
            "f0_vs_reference",
            abs(err_pct) <= case.f0_tol_pct,
            f"{metrics.f0_ghz:.4f} GHz ({err_pct:+.2f} %)",
            f"within {case.f0_tol_pct} % of {case.freq_ghz} GHz",
        ),
    ]
    out.update(
        passed=all(c["passed"] for c in checks),
        f0_ghz=metrics.f0_ghz,
        f0_error_pct=round(err_pct, 3),
        s11_min_db=round(float(s11_db(s11).min()), 3),
        mesh_elements=metrics.mesh_elements,
        checks=checks,
        points=int(freq.size),
    )
    return out


def run_bench(
    store: Store,
    *,
    engine: str = "hfss",
    only: list[str] | None = None,
    wall_time_s: float = 3600.0,
    profile: SolverProfile | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    known = {c.id: c for c in CASES}
    unknown = sorted(set(only or ()) - set(known))
    if unknown:
        raise invalid(f"unknown bench case(s) {unknown}", "UNKNOWN_BENCH_CASE", known=sorted(known))
    cases = [known[c] for c in only] if only else list(CASES)
    profile = profile or resolve_profile()
    say = progress or (lambda _m: None)
    session = new_id()
    deadline = time.time() + wall_time_s
    results = []
    reuse = _DesktopReuse(engine, say)
    reuse.start()
    try:
        for case in cases:
            say(f"bench {case.id}: {case.family} on {case.substrate} at {case.freq_ghz} GHz")
            res = run_case(
                store, case, engine=engine, session=session, profile=profile, deadline=deadline
            )
            if res.get("run_id"):
                reuse.after_job(store.run_dir_for(res["run_id"]))
            say(
                f"  {'PASS' if res['passed'] else 'FAIL'}"
                + (
                    f": f0 {res['f0_ghz']:.4f} GHz ({res['f0_error_pct']:+.2f} %)"
                    if "f0_ghz" in res
                    else ""
                )
            )
            results.append(res)
    finally:
        reuse.close()
    return {
        "engine": engine,
        "simulated": engine == "hfss",
        "profile": profile.name,
        "aedt_version": profile.version if engine == "hfss" else None,
        "passed": all(r["passed"] for r in results),
        "cases": results,
        "note": "checks the solver set-up against closed-form references; not a spec verdict",
    }


def list_cases() -> list[dict[str, Any]]:
    return [asdict(c) for c in CASES]
