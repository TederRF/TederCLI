"""Exact-sample Optimetrics studies: one parametric setup per sample.

A Latin hypercube point is not a linear sweep, so each sample gets its own parametric
setup with one SingleValue variation per variable. All samples run in one AEDT session
and are stored as normal run records.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from ..analysis.metrics import compute_metrics, evaluate, read_touchstone
from ..profile import SolverProfile
from ..schemas import Design
from ..store import Store
from .hfss import SETUP, HfssSolver
from .optimetrics_sweep import _record


def run_samples(
    store: Store,
    design: Design,
    samples: Sequence[dict[str, float]],
    *,
    profile: SolverProfile,
    session: str,
    designs: Sequence[Design] | None = None,
    log: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Solve each sample in one AEDT session.

    `designs`, when given, holds the per-sample geometry (tolerance studies change the
    copper). Each sample still gets its own parametric setup for substrate variables.
    """
    say = log or (lambda _m: None)
    scratch = store.home / "optimetrics" / session
    scratch.mkdir(parents=True, exist_ok=True)
    solver = HfssSolver(profile, parametric=True)
    app = solver.open(scratch / "samples.aedt", scratch)
    rows: list[dict[str, Any]] = []
    try:
        solution = f"{SETUP} : LastAdaptive"
        for i, values in enumerate(samples):
            sample_design = designs[i] if designs is not None else design
            if designs is not None:
                solver.build(app, sample_design, fine=False, farfield=False)
            names = list(values)
            first = names[0]
            param = app.parametrics.add(
                variable=first,
                start_point=values[first],
                end_point=values[first],
                variation_type="SingleValue",
                solution=solution,
                name=f"acli_sample_{i:03d}",
            )
            if not param:
                rows.append({"sample": i, "state": "failed", "vars": values, "error": "setup"})
                continue
            for name in names[1:]:
                param.add_variation(name, values[name], values[name], variation_type="SingleValue")
            if not app.analyze_setup(param.name, cores=profile.core_count, blocking=True):
                rows.append({"sample": i, "state": "failed", "vars": values, "error": "solve"})
                continue
            out = scratch / f"sample_{i:03d}.s1p"
            ok = app.export_touchstone(
                setup=param.name,
                sweep="LastAdaptive",
                output_file=str(out),
                variations=names,
                variations_value=[f"{values[n]:g}" for n in names],
            )
            if not ok or not out.is_file():
                rows.append({"sample": i, "state": "failed", "vars": values, "error": "export"})
                continue
            freq, s11 = read_touchstone(out)
            metrics = compute_metrics(freq, s11, design.spec, engine="hfss")
            verdict = evaluate(design.spec, metrics, freq, s11, simulated=True)
            run_id = _record(
                store, sample_design, values, freq, s11, metrics, verdict, profile, session
            )
            rows.append(
                {
                    "sample": i,
                    "vars": values,
                    "run_id": run_id,
                    "state": "done",
                    "f0_ghz": round(metrics.f0_ghz, 5),
                    "s11_at_f0_db": round(metrics.s11_at_f0_db, 3),
                    "bandwidth_mhz": round(metrics.bandwidth_mhz, 2),
                    "passed": verdict.passed,
                }
            )
            say(f"  sample {i}: {values} -> {metrics.f0_ghz:.4f} GHz")
    finally:
        app.release_desktop(close_projects=True, close_desktop=True)
    return rows
