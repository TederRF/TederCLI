"""Run or summarize a bounded one-variable openEMS patch study."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

CASES: dict[str, tuple[str, str]] = {
    "mesh3": ("--mesh-mm", "3"),
    "mesh2p5": ("--mesh-mm", "2.5"),
    "mesh2": ("--mesh-mm", "2"),
    "mesh1p75": ("--mesh-mm", "1.75"),
    "boundary": ("--air-mm", "80"),
    "feed": ("--feed-cells", "4"),
    "copper": ("--copper", "finite"),
    "material": ("--er", "4.25"),
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(design: Path, out: Path) -> dict[str, Any]:
    cases: dict[str, dict[str, Any]] = {}
    for name, settings in CASES.items():
        log_path = out / f"{name}.log"
        log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        stop = re.search(r"reached after (\d+) timesteps \(([-.\d]+)dB\)", log)
        cells = re.search(r"--> (\d+) FDTD cells", log)
        elapsed = re.search(r"openEMS completed in ([.\d]+) seconds", log)
        solver = re.search(r"openEMS 64bit -- version (\S+)", log)
        csxcad = re.search(r"CSXCAD -- Version: (\S+)", log)
        raw = out / name / "openems.s1p"
        setup = out / name / "setup.xml"
        state: dict[str, Any] = {"args": list(settings), "status": "incomplete"}
        if raw.is_file() and setup.is_file() and cells and elapsed:
            freq, real, imag = np.loadtxt(raw, comments="#", unpack=True)
            reflection = real + 1j * imag
            if not (np.isfinite(reflection).all() and np.all(np.diff(freq) > 0)):
                raise ValueError(f"Invalid trace for {name}")
            spec = json.loads(design.read_text(encoding="utf-8"))["spec"]
            target = float(spec["freq_ghz"]) * 1e9
            gamma_target = np.interp(target, freq, real) + 1j * np.interp(target, freq, imag)
            state.update(
                status="energy_target_reached" if stop else "energy_target_unconfirmed",
                solver=solver[1] if solver else None,
                csxcad=csxcad[1] if csxcad else None,
                mesh_cells=int(cells[1]),
                elapsed_seconds=float(elapsed[1]),
                f0_ghz=float(freq[np.argmin(np.abs(reflection))] / 1e9),
                s11_at_target_db=float(20 * np.log10(max(abs(gamma_target), 1e-15))),
                artifacts={"openems.s1p": digest(raw), "setup.xml": digest(setup)},
            )
            if stop:
                state.update(timesteps=int(stop[1]), final_energy_db=float(stop[2]))
        cases[name] = state
    coarse, fine = cases["mesh2"], cases["mesh1p75"]
    gate: dict[str, Any] = {"status": "incomplete", "f0_limit_pct": 0.5, "s11_limit_db": 1.0}
    if all(row["status"] == "energy_target_reached" for row in (coarse, fine)):
        df = abs(coarse["f0_ghz"] - fine["f0_ghz"]) / fine["f0_ghz"] * 100
        ds = abs(coarse["s11_at_target_db"] - fine["s11_at_target_db"])
        gate.update(
            status="pass" if df <= 0.5 and ds <= 1 else "fail", delta_f0_pct=df, delta_s11_db=ds
        )
    return {
        "schema_version": 1,
        "design_sha256": digest(design),
        "mesh_refinement": gate,
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--summarize-only", action="store_true")
    parser.add_argument("--budget-seconds", type=int, default=1800)
    args = parser.parse_args()
    if not args.summarize_only:
        if not 1 <= args.budget_seconds <= 1800:
            parser.error("budget must be 1–1800 seconds")
        args.output.mkdir(parents=True, exist_ok=False)
        deadline = time.monotonic() + args.budget_seconds
        recipe = Path(__file__).with_name("openems_patch.py")
        for name, settings in CASES.items():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            with (args.output / f"{name}.log").open("wb") as log:
                try:
                    subprocess.run(  # noqa: S603 - fixed executable and direct argument list
                        [
                            sys.executable,
                            str(recipe),
                            str(args.design),
                            str(args.output / name),
                            *settings,
                        ],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=remaining,
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    break
    summary = summarize(args.design, args.output)
    (args.output / "study.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
