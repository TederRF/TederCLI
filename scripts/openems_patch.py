"""Run the gallery's tuned patch with external openEMS/CSXCAD bindings."""

from __future__ import annotations

import argparse
import importlib
import json
import time
from pathlib import Path
from typing import Any

import numpy as np


def build(design: dict[str, Any]) -> tuple[Any, Any, Any]:
    fdtd = importlib.import_module("openEMS").openEMS(NrTS=40000, EndCriteria=1e-4)
    csx = importlib.import_module("CSXCAD").ContinuousStructure()
    fdtd.SetCSX(csx)
    fdtd.SetGaussExcite(2.45e9, 1.1e9)
    fdtd.SetBoundaryCond(["PML_8"] * 6)
    w, length = design["board_mm"]
    substrate = design["substrate"]
    h = substrate["h_mm"]
    conductivity = 2 * np.pi * 2.45e9 * 8.8541878128e-12 * substrate["er"] * substrate["tand"]
    csx.AddMaterial("FR4", epsilon=substrate["er"], kappa=conductivity).AddBox(
        [0, 0, 0], [w, length, h], priority=1
    )
    grid = csx.GetGrid()
    grid.SetDeltaUnit(1e-3)
    for axis, lines in enumerate(
        ([-65, 0, w, w + 65], [-65, 0, length, length + 65], [-65, -h, 0, h / 2, h, 2 * h, h + 65])
    ):
        grid.AddLine(axis, lines)
    for layer, z in (("top", h), ("bottom", 0)):
        metal = csx.AddMetal(layer)
        for polygon in design["layers"][layer]:
            if polygon["holes"]:
                raise ValueError("this patch recipe supports solid copper polygons only")
            points = np.asarray(polygon["exterior"]).T
            metal.AddPolygon(points, norm_dir="z", elevation=z, priority=10)
            if layer == "top":
                for axis in (0, 1):
                    grid.AddLine(axis, points[axis])
    feed = design["port"]
    x, y, half = feed["x_mm"], feed["y_mm"], feed["width_mm"] / 2
    port = fdtd.AddLumpedPort(
        1,
        feed["impedance_ohm"],
        [x - half, y, 0],
        [x + half, y, h],
        "z",
        excite=1,
        priority=20,
    )
    grid.SmoothMeshLines("all", 4, ratio=1.35)
    return fdtd, csx, port


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--setup-only", action="store_true")
    args = parser.parse_args()
    design = json.loads(args.design.read_text(encoding="utf-8"))
    if design["family"] != "patch-rect":
        parser.error("the benchmark recipe requires a rectangular patch")
    args.output.mkdir(parents=True, exist_ok=False)
    fdtd, csx, port = build(design)
    csx.Write2XML(str(args.output / "setup.xml"))
    if args.setup_only:
        return
    started = time.monotonic()
    fdtd.Run(str(args.output.resolve()), numThreads=4)
    freq = np.linspace(1.6e9, 3.4e9, 361)
    port.CalcPort(str(args.output.resolve()), freq, ref_impedance=50)
    s11 = np.asarray(port.uf_ref) / np.asarray(port.uf_inc)
    if not np.isfinite(s11).all() or np.max(np.abs(s11)) > 1.01:
        raise RuntimeError("openEMS returned non-finite or non-passive S11")
    resonance = freq[np.argmin(np.abs(s11))]
    if not 2.0e9 < resonance < 2.7e9 or np.min(np.abs(s11)) > 0.5:
        raise RuntimeError("patch smoke check failed: expected an in-band resonance below -6 dB")
    np.savetxt(
        args.output / "openems.s1p",
        np.column_stack((freq, s11.real, s11.imag)),
        header="# Hz S RI R 50",
        comments="",
    )
    print(f"openEMS completed in {time.monotonic() - started:.1f} seconds", flush=True)


if __name__ == "__main__":
    main()
