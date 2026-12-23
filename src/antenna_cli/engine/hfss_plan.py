"""RAM planning and solve-cache keying for HFSS runs."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..profile import SolverProfile
from ..schemas import Design

SWEEP_POINTS = 281
# Sweep span comes from Spec.sweep_ghz(): 0.6 x target to 1.4 x the highest frequency of interest.
COARSE = {"MaxDeltaS": 0.03, "MaximumPasses": 10, "MinimumPasses": 2}
FINE = {"MaxDeltaS": 0.01, "MaximumPasses": 20, "MinimumPasses": 3}

CACHE_VERSION = 3  # bumped: RAM plan, tasks, and solver mode affect solved output
CACHE_DIR_NAME = ".solve_cache"


def ram_plan(estimated_tets: int, *, ram_limit_gb: float = 12.0, tasks: int = 1) -> dict[str, Any]:
    """Choose a RAM-safe solver configuration for <=16 GB Windows workstations."""
    safe_tasks = 1 if estimated_tets >= 60_000 else max(1, int(tasks))
    solver = "iterative" if estimated_tets >= 120_000 else "direct"
    max_passes = 8 if estimated_tets >= 120_000 else 10
    max_delta_s = 0.03 if estimated_tets >= 80_000 else 0.02
    return {
        "ram_limit_gb": float(ram_limit_gb),
        "tasks": safe_tasks,
        "solver": solver,
        "max_passes": max_passes,
        "max_delta_s": max_delta_s,
    }


def cache_key(
    design: Design,
    profile: SolverProfile,
    *,
    fine: bool,
    farfield: bool,
    solver_plan: dict[str, Any] | None = None,
) -> str:
    """Stable hash of everything that changes the solved answer."""
    blob = json.dumps(
        {
            "v": CACHE_VERSION,
            "design": json.loads(design.model_dump_json()),
            "profile": [
                profile.name,
                profile.version,
                profile.student_version,
                profile.core_count,
                profile.tasks,
            ],
            "fine": fine,
            "farfield": farfield,
            "sweep_points": SWEEP_POINTS,
            "mesh": FINE if fine else COARSE,
            "solver_plan": solver_plan or {},
        },
        sort_keys=True,
        default=str,
    ).encode()
    return hashlib.sha256(blob).hexdigest()[:24]
