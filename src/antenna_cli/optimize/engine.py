"""N-parameter optimization over HFSS solves, with a shared AEDT desktop."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from ..analysis.metrics import read_touchstone, s11_db
from ..design import submit
from ..drc import require_valid
from ..errors import AntennaError
from ..families import get_family
from ..jobs import wait_for_job
from ..mesh import fit_to_budget
from ..profile import SolverProfile, resolve_profile
from ..schemas import Design, Metrics, Verdict
from ..store import Store, new_id
from ..tune.loop import _DesktopReuse
from ..validation import build_report, write_report
from .base import NelderMeadOptimizer, Optimizer, OptunaOptimizer


def _score(spec: Any, metrics: Metrics, verdict: Verdict, run_dir: Path) -> float:
    """Lower is better: band-edge S11 plus a frequency error penalty."""
    freq, s11 = read_touchstone(run_dir / "results.s1p")
    db = s11_db(s11)
    lo, hi = spec.band_ghz()
    if spec.bandwidth_mhz > 0:
        mask = (freq >= lo) & (freq <= hi)
        worst = float(db[mask].max()) if mask.any() else float(db.max())
    else:
        worst = float(np.interp(spec.freq_ghz, freq, db))
    f_error = abs(metrics.f0_ghz - spec.freq_ghz) / spec.freq_ghz * 100.0
    score = float(worst) + 2.0 * f_error
    if not verdict.passed:
        score += 5.0
    return float(score)


def make_optimizer(name: str, seed: int = 0) -> Optimizer:
    if name == "optuna":
        return OptunaOptimizer(seed=seed)
    return NelderMeadOptimizer(seed=seed)


def optimize_design(
    store: Store,
    design_path: Path,
    *,
    engine: str = "hfss",
    optimizer: str = "auto",
    max_evaluations: int = 25,
    wall_time_s: float = 3600.0,
    farfield: bool = False,
    profile: SolverProfile | None = None,
    out: Path | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Optimize all tunable parameters of a family and return the best design/run."""
    design = _load(design_path)
    family = get_family(design.family)
    profile = profile or resolve_profile()
    bounds = family.param_bounds(design)
    session = new_id()
    say = progress or (lambda _m: None)
    deadline = time.time() + wall_time_s
    history: list[dict[str, Any]] = []
    fitted_by_run: dict[str, Design] = {}
    reuse = _DesktopReuse(engine, say)
    reuse.start()

    def evaluate(params: dict[str, float]) -> float:
        try:
            candidate = family.rebuild_params(design, params)
            require_valid(candidate)
            fitted, _, _ = fit_to_budget(candidate, profile)
        except AntennaError as exc:
            say(f"  invalid candidate {params}: {exc.subcode}")
            return 1e6
        job_id = submit(store, fitted, engine=engine, farfield=farfield, session=session)
        job = wait_for_job(store, job_id, timeout=max(1.0, deadline - time.time()))
        if job["state"] != "done":
            return 1e5
        reuse.after_job(Path(job["run_dir"]))
        run = store.get_run(job_id)
        metrics = Metrics(**run["metrics"])
        verdict = Verdict.model_validate(run["verdict"]) if "verdict" in run else None
        if verdict is None:
            verdict = Verdict.model_validate_json(
                (Path(job["run_dir"]) / "verdict.json").read_text(encoding="utf-8")
            )
        freq, s11 = read_touchstone(Path(job["run_dir"]) / "results.s1p")
        report = build_report(
            run_id=job_id,
            design=fitted,
            metrics=metrics,
            verdict=verdict,
            freq_ghz=freq,
            s11=s11,
            profile=profile,
            fine=False,
            farfield=farfield,
        )
        write_report(Path(job["run_dir"]), report)
        score = _score(fitted.spec, metrics, verdict, Path(job["run_dir"]))
        fitted_by_run[job_id] = fitted
        history.append(
            {"params": dict(params), "score": score, "run_id": job_id, "validation": report.overall}
        )
        say(
            f"  {params} -> score {score:.2f}, f0={metrics.f0_ghz:.4f} GHz, "
            f"S11={metrics.s11_at_f0_db:.2f} dB, {report.overall}"
        )
        return score

    backend = optimizer
    if backend == "auto":
        try:
            import optuna  # noqa: F401

            backend = "optuna"
        except ImportError:
            backend = "nelder-mead"
    try:
        result = make_optimizer(backend).optimize(
            bounds,
            evaluate,
            max_evals=max_evaluations,
            deadline=deadline,
            progress=lambda _p, _s: None,
        )
    finally:
        reuse.close()
    best_entry = min(history, key=lambda h: float(h["score"])) if history else None
    best_design = (
        fitted_by_run[str(best_entry["run_id"])]
        if best_entry is not None and str(best_entry["run_id"]) in fitted_by_run
        else (family.rebuild_params(design, result.best_params) if result.best_params else design)
    )
    summary = {
        "family": family.id,
        "optimizer": backend,
        "evaluations": result.evaluations,
        "best_score": result.best_score,
        "best_params": result.best_params,
        "history": history,
    }
    if out is not None:
        from ..design import save_design

        save_design(best_design, out)
        summary["design_file"] = str(out)
    return summary


def _load(path: Path) -> Design:
    from ..design import load_design

    return load_design(path)
