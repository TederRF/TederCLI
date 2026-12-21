"""Automatic tuning of the two knobs (`scale`, `match`) toward a spec.

* `scale` is corrected from the measured resonance: f ~ 1/scale.
* `match` is corrected with a regularized Newton step on Re(S11) at the resonance, which
  is a signed mismatch measure (positive: load above 50 ohm, negative: below).

The loop stops on success, on the iteration or wall-time budget, or on a mesh-limit error.
It always returns the best design seen and an honest verdict.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .. import design as design_mod
from ..analysis.metrics import read_touchstone, tracked_frequency
from ..engine.aedt_session import read_owned_session, stop_owned_session
from ..errors import AntennaError
from ..jobs import wait_for_job
from ..profile import STUDENT, SolverProfile
from ..schemas import Design, Metrics, Verdict
from ..store import Store, new_id

SCALE_LIMITS = (0.3, 3.0)
MATCH_LIMITS = (0.5, 2.0)
MAX_RATIO_STEP = 0.3
MAX_MATCH_STEP = 0.35
PROBE_MATCH_STEP = 0.15
NEWTON_LAMBDA = 1e-4


@dataclass
class Step:
    iteration: int
    job_id: str
    scale: float
    match: float
    f0_ghz: float
    s11_at_f0_db: float
    gamma_re: float
    passed: bool
    mesh_elements: int | None
    tracked_ghz: float | None = None  # lower band edge for wideband designs, else f0


@dataclass
class TuneResult:
    passed: bool
    reason: str
    best_job_id: str | None
    best_design: Design | None
    metrics: Metrics | None
    verdict: Verdict | None
    steps: list[Step] = field(default_factory=list)
    mesh_changes: list[str] = field(default_factory=list)
    session: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "reason": self.reason,
            "session": self.session,
            "best_run": self.best_job_id,
            "iterations": len(self.steps),
            "steps": [s.__dict__ for s in self.steps],
            "metrics": self.metrics.model_dump(mode="json") if self.metrics else None,
            "verdict": self.verdict.model_dump(mode="json") if self.verdict else None,
            "mesh_changes": self.mesh_changes,
            "simulated": bool(self.verdict.simulated) if self.verdict else False,
        }


def _clip(x: float, lim: tuple[float, float]) -> float:
    return float(min(max(x, lim[0]), lim[1]))


def _gamma_at(run_dir: Path, f0: float) -> float:
    freq, s11 = read_touchstone(run_dir / "results.s1p")
    return float(np.interp(f0, freq, s11.real))


def _tracked(step: Step) -> float:
    return step.tracked_ghz if step.tracked_ghz is not None else step.f0_ghz


def _cost(step: Step, target_ghz: float) -> float:
    return abs(_tracked(step) - target_ghz) / target_ghz + abs(step.gamma_re)


def next_knobs(history: list[Step], target_ghz: float) -> tuple[float, float]:
    """Pick the next (scale, match) from the measurement history."""
    last = history[-1]
    ratio = _tracked(last) / target_ghz
    ratio = float(min(max(ratio, 1 - MAX_RATIO_STEP), 1 + MAX_RATIO_STEP))
    scale = _clip(last.scale * ratio, SCALE_LIMITS)

    # Matching: use the two most recent points with distinct `match` to get a slope.
    pts = [(s.match, s.gamma_re) for s in history]
    slope = None
    for (m0, g0), (m1, g1) in zip(pts[:-1], pts[1:], strict=False):
        if abs(m1 - m0) > 1e-9:
            slope = (g1 - g0) / (m1 - m0)
    gamma = last.gamma_re
    if abs(gamma) < 0.05:  # already well matched; do not disturb
        return scale, last.match
    if slope is None or abs(slope) < 1e-6:
        match = last.match * (1 + PROBE_MATCH_STEP)
    else:
        step = -slope * gamma / (slope * slope + NEWTON_LAMBDA)
        step = float(min(max(step, -MAX_MATCH_STEP), MAX_MATCH_STEP))
        match = last.match + step
    return scale, _clip(match, MATCH_LIMITS)


class _DesktopReuse:
    """Keep one AEDT desktop alive across a tune session, then stop it.

    A cold AEDT launch costs about 20 s on a full 2024 R1 install. The first solve of a tune
    session starts a desktop and leaves it running; every later solve attaches to it. The
    desktop is stopped in `close()`, including on cancellation or error. If the caller already
    set ANTENNA_AEDT_PID, the user's session is used and never stopped by us.
    """

    def __init__(self, engine: str, say: Callable[[str], None]) -> None:
        self.enabled = engine == "hfss" and not os.environ.get("ANTENNA_AEDT_PID")
        self.say = say
        self.pid: int | None = None
        self.owner_run: Path | None = None

    def start(self) -> None:
        if self.enabled:
            os.environ["ANTENNA_KEEP_DESKTOP"] = "1"

    def after_job(self, run_dir: Path) -> None:
        if not self.enabled or self.pid is not None:
            return
        rec = read_owned_session(run_dir)
        if rec and rec.get("aedt_pid"):
            self.pid = int(rec["aedt_pid"])
            self.owner_run = run_dir
            os.environ["ANTENNA_AEDT_PID"] = str(self.pid)
            self.say(f"  reusing AEDT desktop pid {self.pid} for the next iteration")

    def close(self) -> None:
        if not self.enabled:
            return
        os.environ.pop("ANTENNA_KEEP_DESKTOP", None)
        os.environ.pop("ANTENNA_AEDT_PID", None)
        if self.owner_run is not None:
            stop_owned_session(self.owner_run)
            self.say(f"  stopped AEDT desktop pid {self.pid} started for this tune")


#: Checks that need far-field data. Tune iterations solve S11 only (fast); these checks are
#: decided by the final verification solve, which requests the far field.
FARFIELD_CHECKS = frozenset({"gain", "axial_ratio"})


def needs_farfield(spec: Any) -> bool:
    """True when the spec has an acceptance check that only a far-field solve can decide."""
    return spec.gain_min_dbi is not None or spec.polarization == "circular"


def _spec_checks_pass(verdict: Verdict | None, *, defer_farfield: bool = False) -> bool:
    """True when every acceptance check except the convergence gate passes.

    With `defer_farfield`, gain and axial-ratio checks are left to the final far-field solve.
    """
    if verdict is None:
        return False
    skip = {"converged", *(FARFIELD_CHECKS if defer_farfield else ())}
    return all(c.passed for c in verdict.checks if c.name not in skip)


def tune(
    store: Store,
    design: Design,
    *,
    engine: str,
    max_iter: int = 8,
    wall_time_s: float = 3600.0,
    final_fine: bool = True,
    farfield: bool = False,
    profile: SolverProfile = STUDENT,
    progress: Callable[[str], None] | None = None,
) -> TuneResult:
    """Iterate solve -> measure -> update until the spec passes or a budget is exhausted."""
    say = progress or (lambda _msg: None)
    session = new_id()
    result = TuneResult(False, "", None, None, None, None, session=session)
    deadline = time.time() + wall_time_s
    scale = float(design.params.get("scale", 1.0))
    match = float(design.params.get("match", 1.0))
    target = design.spec.freq_ghz
    best: tuple[float, Step, Design] | None = None
    current = design
    defer_ff = needs_farfield(design.spec)
    farfield = farfield or defer_ff
    reuse = _DesktopReuse(engine, say)
    reuse.start()
    try:
        for i in range(1, max_iter + 1):
            if time.time() > deadline:
                result.reason = "wall-time budget exhausted"
                break
            try:
                bundle = design_mod.rebuild_checked(
                    current, scale=scale, match=match, profile=profile
                )
            except AntennaError as exc:
                result.reason = f"{exc.subcode}: {exc.message}"
                break
            result.mesh_changes = bundle.changes or result.mesh_changes
            current = bundle.design
            job_id = design_mod.submit(
                store, current, engine=engine, farfield=False, session=session
            )
            say(f"iteration {i}: scale={scale:.4f} match={match:.4f} -> job {job_id}")
            job = wait_for_job(store, job_id, timeout=max(1.0, deadline - time.time()))
            if job["state"] != "done":
                err = job.get("error") or {}
                result.reason = f"job {job_id} {job['state']}: {err.get('message', 'no detail')}"
                break
            reuse.after_job(Path(job["run_dir"]))
            run = store.get_run(job_id)
            metrics = Metrics(**run["metrics"])
            verdict = Verdict.model_validate_json(
                (Path(job["run_dir"]) / "verdict.json").read_text(encoding="utf-8")
            )
            step = Step(
                iteration=i,
                job_id=job_id,
                scale=scale,
                match=match,
                f0_ghz=metrics.f0_ghz,
                s11_at_f0_db=metrics.s11_at_f0_db,
                gamma_re=_gamma_at(Path(job["run_dir"]), metrics.f0_ghz),
                passed=verdict.passed,
                mesh_elements=metrics.mesh_elements,
                tracked_ghz=tracked_frequency(current.spec, metrics),
            )
            result.steps.append(step)
            cost = _cost(step, target)
            if best is None or cost < best[0] or verdict.passed:
                best = (cost, step, current)
                result.best_job_id, result.best_design = job_id, current
                result.metrics, result.verdict = metrics, verdict
            say(
                f"  f0={metrics.f0_ghz:.4f} GHz, S11={metrics.s11_at_f0_db:.2f} dB, "
                f"passed={verdict.passed}"
            )
            if verdict.passed or _spec_checks_pass(verdict, defer_farfield=defer_ff):
                result.passed = verdict.passed
                if verdict.passed:
                    result.reason = "specification met"
                elif defer_ff and engine != "hfss":
                    result.reason = (
                        "S11 spec met; gain/axial ratio need a far-field solve on the hfss engine"
                    )
                else:
                    result.reason = "spec met; fine-mesh and far-field verification required"
                break
            scale, match = next_knobs(result.steps, target)
        else:
            result.reason = f"iteration budget ({max_iter}) exhausted without meeting the spec"
        if not result.reason:
            result.reason = "stopped"
        if (
            (result.passed or _spec_checks_pass(result.verdict, defer_farfield=defer_ff))
            and final_fine
            and engine == "hfss"
            and result.best_design is not None
        ):
            result = _final_fine_check(store, result, engine, session, farfield, say)
        return result
    finally:
        reuse.close()


def _final_fine_check(
    store: Store,
    result: TuneResult,
    engine: str,
    session: str,
    farfield: bool,
    say: Callable[[str], None],
) -> TuneResult:
    """Re-solve the winning design with the strict mesh criterion; the verdict can only get worse."""
    assert result.best_design is not None
    say("final fine-mesh verification")
    job_id = design_mod.submit(
        store, result.best_design, engine=engine, farfield=farfield, fine=True, session=session
    )
    job = wait_for_job(store, job_id)
    if job["state"] != "done":
        result.passed = False
        result.reason = (
            f"final verification {job['state']}: {(job.get('error') or {}).get('message', '')}"
        )
        return result
    run = store.get_run(job_id)
    metrics = Metrics(**run["metrics"])
    verdict = Verdict.model_validate_json(
        (Path(job["run_dir"]) / "verdict.json").read_text(encoding="utf-8")
    )
    result.best_job_id, result.metrics, result.verdict = job_id, metrics, verdict
    result.passed = verdict.passed and (
        metrics.converged_delta_s is None or metrics.converged_delta_s <= 0.01
    )
    if result.passed:
        result.reason = "specification met after fine-mesh verification"
    else:
        failed = [c.name for c in verdict.checks if not c.passed]
        result.reason = "failed fine-mesh verification" + (
            f": {', '.join(failed)}" if failed else ""
        )
    return result


def write_tune_report(path: Path, result: TuneResult) -> None:
    path.write_text(json.dumps(result.to_dict(), indent=2, default=str), encoding="utf-8")
