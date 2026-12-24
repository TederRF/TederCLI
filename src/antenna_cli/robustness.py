"""Tolerance and yield study (validation gate 4).

The fabricated board is the nominal geometry on a laminate whose permittivity, thickness and
loss tangent vary within the datasheet tolerance, with copper edges over- or under-etched.
Each sample keeps the nominal geometry (it is NOT re-synthesised) and is solved like any
other run. Samples are spread over the tolerance box with Latin hypercube sampling, so a
small budget still covers every corner direction.

Yield is the fraction of completed samples whose spec checks pass. The convergence gate and
far-field checks (gain, axial ratio) are excluded: samples solve S11 only.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from shapely.affinity import scale
from shapely.geometry import box
from shapely.ops import unary_union

from .analysis.metrics import read_touchstone, s11_db
from .design import submit
from .drc import require_valid
from .errors import AntennaError, invalid
from .geometry import from_models, to_models
from .jobs import wait_for_job
from .mesh import fit_to_budget
from .profile import SolverProfile, resolve_profile
from .schemas import Design, Metrics, Verdict
from .store import Store, new_id
from .tune.loop import _DesktopReuse, _spec_checks_pass

RESULT_FILE = "tolerance_yield.json"
DEFAULT_MIN_YIELD = 0.9


@dataclass(frozen=True)
class Tolerances:
    """Plus/minus limits. Defaults are typical laminate and etch tolerances; use your fab's."""

    er_pct: float = 3.0
    h_pct: float = 5.0
    tand_pct: float = 20.0
    etch_mm: float = 0.025

    def __post_init__(self) -> None:
        if min(self.er_pct, self.h_pct, self.tand_pct, self.etch_mm) < 0:
            raise invalid("tolerances must be zero or positive", "BAD_TOLERANCE")
        if self.er_pct >= 50 or self.h_pct >= 50 or self.tand_pct >= 100:
            raise invalid("tolerance too large to be a manufacturing spread", "BAD_TOLERANCE")


def latin_hypercube(n: int, dims: int, seed: int = 0) -> np.ndarray:
    """n points in [-1, 1]^dims, one per stratum in every dimension."""
    if n < 1:
        raise invalid("need at least one sample", "BAD_SAMPLES")
    rng = np.random.default_rng(seed)
    u = np.empty((n, dims))
    for d in range(dims):
        u[:, d] = (rng.permutation(n) + rng.random(n)) / n
    return 2.0 * u - 1.0


def _etch_layer(models: list[Any], delta_mm: float, board: Any) -> list[Any]:
    """Grow (delta > 0) or shrink (delta < 0) copper edges, keeping contact with the port edge.

    The lumped port sits on the board edge at y = 0. A shrunk trace must still touch it, so
    the original copper inside a thin strip along that edge is kept.
    """
    if not models or abs(delta_mm) < 1e-9:
        return models
    geom = from_models(models)
    # Mirror about y = 0 so the port edge becomes an interior line: copper there keeps its
    # contact with the port while every other edge moves by delta.
    doubled = unary_union([geom, scale(geom, xfact=1.0, yfact=-1.0, origin=(0.0, 0.0))])
    moved = doubled.buffer(delta_mm, join_style="mitre").intersection(board)
    return to_models(moved)


def perturb(design: Design, x: np.ndarray, tol: Tolerances, index: int) -> Design:
    """The nominal design on a laminate/etch sample x in [-1, 1]^4 (er, h, tand, etch)."""
    sub = design.substrate
    new_sub = sub.model_copy(
        update={
            "er": float(sub.er * (1 + x[0] * tol.er_pct / 100)),
            "h_mm": float(sub.h_mm * (1 + x[1] * tol.h_pct / 100)),
            "tand": float(sub.tand * (1 + x[2] * tol.tand_pct / 100)),
        }
    )
    w, h = design.board_mm
    board = box(0.0, 0.0, w, h)
    delta = float(x[3] * tol.etch_mm)
    layers = {k: _etch_layer(v, delta, board) for k, v in design.layers.items()}
    return design.model_copy(
        update={
            "name": f"{design.name}_mc{index:03d}",
            "substrate": new_sub,
            "layers": layers,
            "notes": [
                *design.notes,
                f"tolerance sample {index}: er {new_sub.er:.4f}, h {new_sub.h_mm:.4f} mm, "
                f"tand {new_sub.tand:.5f}, etch {delta * 1000:+.1f} um",
            ],
        }
    )


def _percentiles(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    p5, p50, p95 = np.percentile(np.asarray(values, dtype=float), [5, 50, 95])
    return {"p5": round(float(p5), 5), "p50": round(float(p50), 5), "p95": round(float(p95), 5)}


def worst_band_s11(
    freq: np.ndarray, reflection: np.ndarray, low: float, high: float
) -> float | None:
    """Return the worst sampled S11, including both band edges if covered."""
    if low < freq[0] or high > freq[-1]:
        return None
    grid = np.r_[low, freq[(freq > low) & (freq < high)], high]
    interpolated = np.interp(grid, freq, reflection.real) + 1j * np.interp(
        grid, freq, reflection.imag
    )
    return float(np.max(s11_db(interpolated)))


def _band_yield(rows: list[dict[str, Any]], limit_db: float) -> dict[str, Any]:
    covered = [r for r in rows if r["worst_band_s11_db"] is not None]
    worst = max(covered, key=lambda r: r["worst_band_s11_db"], default=None)
    sensitivity: dict[str, float | None] = {}
    for key in ("er", "h_mm", "tand", "etch_mm"):
        x = np.array([r[key] for r in covered])
        y = np.array([r["worst_band_s11_db"] for r in covered])
        sensitivity[key] = (
            float(np.corrcoef(x, y)[0, 1])
            if len(x) >= 3 and np.ptp(x) > 0 and np.ptp(y) > 0
            else None
        )
    passes = sum(r["worst_band_s11_db"] <= limit_db for r in covered)
    return {
        "samples_with_band_coverage": len(covered),
        "samples_passing_band": passes,
        "sampled_band_pass_fraction": passes / len(covered) if covered else None,
        "worst_observed_sample": worst,
        "pearson_correlation_with_worst_s11_db": sensitivity,
    }


def run_yield_study(
    store: Store,
    design: Design,
    *,
    engine: str = "hfss",
    samples: int = 20,
    tolerances: Tolerances | None = None,
    min_yield: float = DEFAULT_MIN_YIELD,
    seed: int = 0,
    wall_time_s: float = 7200.0,
    profile: SolverProfile | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Solve `samples` manufacturing variants of `design`; return yield and spreads."""
    if not 0 < min_yield <= 1:
        raise invalid("min_yield must be in (0, 1]", "BAD_MIN_YIELD")
    tol = tolerances or Tolerances()
    profile = profile or resolve_profile()
    say = progress or (lambda _m: None)
    spec = design.spec
    half_bw = spec.bandwidth_mhz / 2000
    band = (spec.freq_ghz - half_bw, spec.freq_ghz + half_bw)
    session = new_id()
    deadline = time.time() + wall_time_s
    points = latin_hypercube(samples, 4, seed)
    rows: list[dict[str, Any]] = []
    reuse = _DesktopReuse(engine, say)
    reuse.start()
    try:
        for i, x in enumerate(points):
            if time.time() > deadline:
                say("wall-time budget exhausted; stopping the study")
                break
            candidate = perturb(design, x, tol, i)
            row: dict[str, Any] = {
                "sample": i,
                "er": round(float(candidate.substrate.er), 5),
                "h_mm": round(float(candidate.substrate.h_mm), 5),
                "tand": round(float(candidate.substrate.tand), 6),
                "etch_mm": round(float(x[3] * tol.etch_mm), 5),
            }
            try:
                require_valid(candidate)
                fitted, _, _ = fit_to_budget(candidate, profile)
            except AntennaError as exc:
                row.update(status="invalid", reason=exc.subcode)
                rows.append(row)
                continue
            job_id = submit(store, fitted, engine=engine, farfield=False, session=session)
            job = wait_for_job(store, job_id, timeout=max(1.0, deadline - time.time()))
            if job["state"] != "done":
                row.update(status="failed", run_id=job_id, reason=job["state"])
                rows.append(row)
                continue
            run_dir = Path(job["run_dir"])
            reuse.after_job(run_dir)
            metrics = Metrics.model_validate_json(
                (run_dir / "metrics.json").read_text(encoding="utf-8")
            )
            verdict = Verdict.model_validate_json(
                (run_dir / "verdict.json").read_text(encoding="utf-8")
            )
            freq, s11 = read_touchstone(run_dir / "results.s1p")
            at_target = float(np.interp(spec.freq_ghz, freq, s11_db(s11)))
            ok = _spec_checks_pass(verdict, defer_farfield=True)
            row.update(
                status="done",
                run_id=job_id,
                f0_ghz=round(metrics.f0_ghz, 5),
                s11_at_target_db=round(at_target, 3),
                bandwidth_mhz=round(metrics.bandwidth_mhz, 2),
                worst_band_s11_db=worst_band_s11(freq, s11, *band),
                passed=ok,
            )
            rows.append(row)
            say(
                f"sample {i + 1}/{samples}: er={row['er']}, h={row['h_mm']} mm, "
                f"etch={row['etch_mm'] * 1000:+.1f} um -> f0={metrics.f0_ghz:.4f} GHz, "
                f"S11@target={at_target:.2f} dB, {'pass' if ok else 'fail'}"
            )
    finally:
        reuse.close()
    done = [r for r in rows if r["status"] == "done"]
    n_pass = sum(1 for r in done if r["passed"])
    value = n_pass / len(done) if done else None
    return {
        "design": design.name,
        "family": design.family,
        "engine": engine,
        "simulated": engine == "hfss",
        "method": "Latin hypercube over er, h, tan(delta) and etch; nominal geometry kept",
        "seed": seed,
        "tolerances": asdict(tol),
        "samples_requested": samples,
        "samples_completed": len(done),
        "samples_not_evaluated": samples - len(done),
        "samples_not_started": samples - len(rows),
        "study_complete": len(done) == samples,
        "band_ghz": list(band),
        "sample_source": "solver",
        **_band_yield(done, spec.s11_max_db),
        "passed": n_pass,
        "yield": None if value is None else round(value, 4),
        "min_yield": min_yield,
        "meets_min_yield": value is not None and value >= min_yield,
        "f0_ghz": _percentiles([r["f0_ghz"] for r in done]),
        "s11_at_target_db": _percentiles([r["s11_at_target_db"] for r in done]),
        "bandwidth_mhz": _percentiles([r["bandwidth_mhz"] for r in done]),
        "excluded_checks": ["converged", "gain", "axial_ratio"],
        "rows": rows,
    }


def write_result(run_dir: Path, summary: dict[str, Any]) -> Path:
    path = run_dir / RESULT_FILE
    path.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    return path


def read_result(run_dir: Path) -> dict[str, Any] | None:
    path = run_dir / RESULT_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
