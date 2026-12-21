"""Run real HFSS for the supported patch families and write golden summaries.

Usage (on a machine with Ansys HFSS):
    python scripts/run_family_goldens.py --out tests/golden/families

Each golden stores the design hash, solver/profile, mesh, convergence, metrics and verdict.
It also records the spec and tolerances used by `tests/integration/test_family_goldens.py`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from antenna_cli import service
from antenna_cli.manifest import read_manifest
from antenna_cli.store import Store

FAMILIES = {
    "patch-rect": {"freq_ghz": 2.45, "bandwidth_mhz": 0.0, "size_mm": [50, 50]},
    "patch-shorted": {"freq_ghz": 2.45, "bandwidth_mhz": 0.0, "size_mm": [50, 30]},
    "patch-u-slot": {
        "freq_ghz": 2.45,
        "bandwidth_mhz": 0.0,
        "size_mm": [50, 50],
        "f0_tol_pct": 1.5,
    },
}
TOLERANCES = {"f0_pct": 3.0, "s11_db": 3.0, "bandwidth_pct": 35.0, "mesh_pct": 40.0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("tests/golden/families"))
    ap.add_argument("--home", type=Path, default=Path(".antenna-goldens"))
    ap.add_argument("--only", choices=sorted(FAMILIES), action="append")
    ap.add_argument("--max-iter", type=int, default=8)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    store = Store(args.home)
    selected = args.only or sorted(FAMILIES)
    for family in selected:
        spec = {"freq_ghz": 2.45, "substrate": "fr4", "size_mm": [50, 50], **FAMILIES[family]}
        out = args.home / "create" / family
        summary = service.create(
            store,
            spec,
            image=None,
            engine="hfss",
            out=out,
            family=family,
            max_iter=args.max_iter,
            wall_time_s=3600,
        )
        tune = summary["tune"]
        if not tune.get("best_run") or not tune.get("metrics"):
            raise SystemExit(f"{family}: no completed run; cannot write a golden")
        manifest = read_manifest(store.run_dir_for(tune["best_run"]))
        if manifest is None:
            raise SystemExit(f"{family}: manifest missing for {tune['best_run']}")
        golden = {
            "family": family,
            "spec": spec,
            "solver": manifest.engine,
            "design_hash": manifest.design_hash,
            "mesh": manifest.mesh,
            "metrics": tune["metrics"],
            "verdict": tune["verdict"],
            "tolerances": TOLERANCES,
            "source": "measured by scripts/run_family_goldens.py on this machine",
        }
        path = args.out / f"{family}.json"
        path.write_text(json.dumps(golden, indent=2, default=str), encoding="utf-8")
        print(f"wrote {path} (passed={tune['passed']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
