"""Optimetrics parametric sweeps: one AEDT session for all variations.

Requires F4 parametric geometry and an Optimetrics licence. Results come from HFSS's own
Touchstone export for each variation, then become normal run records in the store.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from typing import Any

from ..analysis.metrics import compute_metrics, evaluate, read_touchstone, write_touchstone
from ..profile import SolverProfile
from ..schemas import Design, JobState
from ..store import Store
from ..validation import build_report, write_report
from .hfss import SETUP, HfssSolver


def _variation_values(names: Sequence[str], combo: dict[str, float]) -> list[str]:
    return [f"{combo[n]:g}" for n in names]


def run_variations(
    store: Store,
    design: Design,
    variables: dict[str, list[float]],
    *,
    profile: SolverProfile,
    session: str,
    log: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Solve `variables` as one Optimetrics sweep and record every variation."""
    say = log or (lambda _m: None)
    names = list(variables)
    combos: list[dict[str, float]] = [{}]
    for name in names:
        combos = [{**c, name: v} for c in combos for v in variables[name]]
    scratch = store.home / "optimetrics" / session
    scratch.mkdir(parents=True, exist_ok=True)
    solver = HfssSolver(profile, parametric=True)
    app = solver.open(scratch / "sweep.aedt", scratch)
    rows: list[dict[str, Any]] = []
    try:
        solver.build(app, design, fine=False, farfield=False)
        solution = f"{SETUP} : LastAdaptive"
        first = names[0]
        param = app.parametrics.add(
            variable=first,
            start_point=min(variables[first]),
            end_point=max(variables[first]),
            step=len(variables[first]),
            variation_type="LinearCount",
            solution=solution,
            name="acli_sweep",
        )
        if not param:
            raise RuntimeError(f"could not create the parametric setup for {first}")
        for name in names[1:]:
            param.add_variation(
                name,
                min(variables[name]),
                max(variables[name]),
                step=len(variables[name]),
                variation_type="LinearCount",
            )
        if not app.analyze_setup(param.name, cores=profile.core_count, blocking=True):
            raise RuntimeError("Optimetrics solve failed")
        for i, combo in enumerate(combos):
            out = scratch / f"variation_{i:03d}.s1p"
            ok = app.export_touchstone(
                setup=param.name,
                sweep="LastAdaptive",
                output_file=str(out),
                variations=names,
                variations_value=_variation_values(names, combo),
            )
            if not ok or not out.is_file():
                rows.append({"vars": combo, "state": "failed", "error": "no Touchstone export"})
                continue
            freq, s11 = read_touchstone(out)
            metrics = compute_metrics(freq, s11, design.spec, engine="hfss")
            verdict = evaluate(design.spec, metrics, freq, s11, simulated=True)
            run_id = _record(store, design, combo, freq, s11, metrics, verdict, profile, session)
            rows.append(
                {
                    "vars": combo,
                    "run_id": run_id,
                    "state": "done",
                    "f0_ghz": round(metrics.f0_ghz, 5),
                    "s11_at_target_db": round(
                        float(
                            __import__("numpy").interp(
                                design.spec.freq_ghz,
                                freq,
                                20
                                * __import__("numpy").log10(
                                    __import__("numpy").maximum(abs(s11), 1e-12)
                                ),
                            )
                        ),
                        3,
                    ),
                    "bandwidth_mhz": round(metrics.bandwidth_mhz, 2),
                    "passed": verdict.passed,
                }
            )
            say(f"  {combo} -> {metrics.f0_ghz:.4f} GHz")
    finally:
        app.release_desktop(close_projects=True, close_desktop=True)
    return rows


def _record(
    store: Store,
    design: Design,
    values: dict[str, float],
    freq: Any,
    s11: Any,
    metrics: Any,
    verdict: Any,
    profile: SolverProfile,
    session: str,
) -> str:
    """Write a normal run record for one variation."""
    job_id = store.create_job(
        name=f"{design.name}_var", engine="hfss", farfield=False, session=session
    )
    run_dir = store.run_dir_for(job_id)
    candidate = design.model_copy(update={"params": {**design.params, "hfss_vars": values}})
    (run_dir / "design.json").write_text(candidate.model_dump_json(indent=2), encoding="utf-8")
    write_touchstone(run_dir / "results.s1p", freq, s11)
    (run_dir / "metrics.json").write_text(metrics.model_dump_json(indent=2), encoding="utf-8")
    (run_dir / "verdict.json").write_text(verdict.model_dump_json(indent=2), encoding="utf-8")
    report = build_report(
        run_id=job_id,
        design=candidate,
        metrics=metrics,
        verdict=verdict,
        freq_ghz=freq,
        s11=s11,
        profile=profile,
        fine=False,
        farfield=False,
    )
    write_report(run_dir, report)
    store.insert_run(
        {
            "id": job_id,
            "family": design.family,
            "name": design.name,
            "freq_ghz": design.spec.freq_ghz,
            "substrate": design.substrate.id,
            "engine": "hfss",
            "simulated": 1,
            "f0_ghz": metrics.f0_ghz,
            "s11_at_f0_db": metrics.s11_at_f0_db,
            "bandwidth_mhz": metrics.bandwidth_mhz,
            "gain_dbi": metrics.gain_dbi,
            "passed": int(verdict.passed),
            "created": time.time(),
            "session": session,
            "params_json": json.dumps(candidate.params, default=str),
            "metrics_json": metrics.model_dump_json(),
            "validation_json": report.model_dump_json(),
        }
    )
    store.finish_job(job_id, JobState.DONE)
    return job_id
