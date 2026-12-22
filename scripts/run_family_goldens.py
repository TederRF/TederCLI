"""Run real HFSS for the closed-form families and write golden summaries.

Usage (on a machine with Ansys HFSS):
    python scripts/run_family_goldens.py --out tests/golden/families --report goldens.json

A golden is written only when the tuned design passes its spec, including the fine-mesh
verification. Families that fail are listed in the report with the reason, so they are
never published as golden. Each golden stores the design hash, solver/profile, mesh,
convergence, metrics and verdict, plus the spec and tolerances that
`tests/integration/test_family_goldens.py` replays.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from antenna_cli import service
from antenna_cli.errors import AntennaError
from antenna_cli.manifest import read_manifest
from antenna_cli.store import Store

# FR-4. These are the families that passed a real-HFSS golden on Ansys 2024 R1.
FAMILIES: dict[str, dict[str, Any]] = {
    "patch-rect": {"freq_ghz": 2.45, "size_mm": [50, 50]},
    "patch-shorted": {"freq_ghz": 2.45, "size_mm": [50, 30]},
    "patch-u-slot": {"freq_ghz": 2.45, "size_mm": [50, 50], "f0_tol_pct": 1.5},
    "slot": {"freq_ghz": 2.45},
    "dipole-printed": {"freq_ghz": 2.45},
    "image-slot": {"freq_ghz": 2.45, "size_mm": [70, 70], "role": "slot", "f0_tol_pct": 2.0},
    "image-ground-cut": {
        "freq_ghz": 2.45,
        "size_mm": [60, 60],
        "role": "ground-cut",
        "f0_tol_pct": 2.0,
    },
}
#: Image families trace this silhouette (stored next to the goldens).
IMAGE_FAMILIES = {"image-slot", "image-ground-cut"}
SILHOUETTE = "silhouette.png"
TOLERANCES = {"f0_pct": 3.0, "s11_db": 3.0, "bandwidth_pct": 35.0, "mesh_pct": 40.0}


def run_one(
    store: Store, family: str, home: Path, max_iter: int, golden_dir: Path
) -> dict[str, Any]:
    spec = {"substrate": "fr4", "bandwidth_mhz": 0.0, **FAMILIES[family]}
    image = golden_dir / SILHOUETTE if family in IMAGE_FAMILIES else None
    started = time.time()
    try:
        summary = service.create(
            store,
            spec,
            image=image,
            engine="hfss",
            out=home / "create" / family,
            family=family,
            max_iter=max_iter,
            wall_time_s=5400,
        )
    except AntennaError as exc:
        return {"family": family, "spec": spec, "passed": False, "reason": exc.subcode}
    tune = summary["tune"]
    out: dict[str, Any] = {
        "family": family,
        "spec": spec,
        "passed": bool(tune["passed"]),
        "reason": tune["reason"],
        "iterations": tune["iterations"],
        "best_run": tune.get("best_run"),
        "metrics": tune.get("metrics"),
        "elapsed_s": round(time.time() - started, 1),
    }
    if tune["passed"] and tune.get("best_run"):
        manifest = read_manifest(store.run_dir_for(tune["best_run"]))
        if manifest is None:
            out.update(passed=False, reason="manifest missing")
            return out
        out["golden"] = {
            "family": family,
            "spec": spec,
            "image": SILHOUETTE if image else None,
            "solver": manifest.engine,
            "design_hash": manifest.design_hash,
            "mesh": manifest.mesh,
            "metrics": tune["metrics"],
            "verdict": tune["verdict"],
            "tolerances": TOLERANCES,
            "source": "measured by scripts/run_family_goldens.py on this machine",
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("tests/golden/families"))
    ap.add_argument("--home", type=Path, default=Path(".antenna-goldens"))
    ap.add_argument("--only", choices=sorted(FAMILIES), action="append")
    ap.add_argument("--max-iter", type=int, default=8)
    ap.add_argument("--report", type=Path, help="write every family's outcome here")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    store = Store(args.home)
    results = []
    for family in args.only or sorted(FAMILIES):
        res = run_one(store, family, args.home, args.max_iter, args.out)
        golden = res.pop("golden", None)
        if golden is not None:
            path = args.out / f"{family}.json"
            path.write_text(json.dumps(golden, indent=2, default=str), encoding="utf-8")
            print(f"{family}: PASSED, wrote {path}", flush=True)
        else:
            print(f"{family}: not golden ({res['reason']})", flush=True)
        results.append(res)
        if args.report:
            args.report.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
