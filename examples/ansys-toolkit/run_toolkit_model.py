"""Run one Ansys Antenna Toolkit model on Ansys EDT 2024 R1 or later through PyAEDT 1.9.

The Ansys toolkit (https://github.com/ansys/pyaedt-toolkits-antenna, MIT) targets current
AEDT and PyAEDT >= 1.11 through `ansys-aedt-toolkits-common`. Its antenna model classes only
need PyAEDT APIs that 1.9 already has, so they run on older AEDT with three adjustments,
all made here and none made to the toolkit's own code:

1. Source checkouts have no package metadata; `importlib.metadata.version` is answered
   for the two toolkit packages so their `__init__` imports succeed.
2. AEDT 2024 R1 needs the plain `-grpcsrv <port>` launch argument
   (`PYAEDT_USE_PRE_GRPC_ARGS=True`) with insecure local gRPC.
3. PyAEDT 1.9's report API queries every design variable through `GetObjType`, which
   AEDT 2024 R1 rejects over gRPC for the toolkit's parametric designs. S11 is read from
   HFSS's own Touchstone export instead.

Example (from the antenna-cli folder, with the toolkit cloned next to it):

    python examples/ansys-toolkit/run_toolkit_model.py \
        --toolkit-src ../reference/pyaedt-toolkits-antenna \
        --common-src ../reference/pyaedt-toolkits-common \
        --model RectangularPatchProbe --freq 2.45 --out runs/toolkit
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

_TOOLKIT_PREFIXES = ("ansys.aedt.toolkits", "ansys-aedt-toolkits")


def _allow_source_checkouts(*src_roots: Path) -> None:
    for root in src_roots:
        sys.path.insert(0, str(root / "src"))
    real_version = md.version

    def version(name: str) -> str:
        if name.startswith(_TOOLKIT_PREFIXES):
            try:
                return real_version(name)
            except md.PackageNotFoundError:
                return "0.0.0+source"
        return real_version(name)

    md.version = version


def _model_class(name: str) -> Any:
    from ansys.aedt.toolkits.antenna.backend import antenna_models

    cls = getattr(antenna_models, name, None)
    if not isinstance(cls, type):
        names = sorted(n for n, v in vars(antenna_models).items() if isinstance(v, type))
        sys.exit(f"unknown toolkit model {name!r}; available: {', '.join(names)}")
    return cls


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--toolkit-src", type=Path, help="clone of pyaedt-toolkits-antenna")
    ap.add_argument("--common-src", type=Path, help="clone of pyaedt-toolkits-common")
    ap.add_argument("--model", default="RectangularPatchProbe")
    ap.add_argument("--freq", type=float, default=2.45, help="centre frequency, GHz")
    ap.add_argument("--band", type=float, nargs=2, metavar=("START", "STOP"), help="GHz")
    ap.add_argument("--aedt", default="2024.1", help="AEDT version, 2024.1 or later")
    ap.add_argument("--cores", type=int, default=4)
    ap.add_argument("--out", type=Path, default=Path("runs/toolkit"))
    args = ap.parse_args()

    _allow_source_checkouts(*[p for p in (args.common_src, args.toolkit_src) if p])
    os.environ.setdefault("PYAEDT_USE_PRE_GRPC_ARGS", "True")

    import ansys.aedt.core as core
    from ansys.aedt.core import Hfss, settings

    from antenna_cli.analysis.metrics import read_touchstone, s11_db

    cls = _model_class(args.model)
    out = (args.out / args.model).resolve()
    out.mkdir(parents=True, exist_ok=True)
    os.chdir(out)  # AEDT writes batch.log into the working directory
    settings.grpc_secure_mode = False
    settings.release_on_exception = False

    defaults = getattr(cls, "_default_input_parameters", {})
    if "start_frequency" in defaults:
        lo, hi = args.band or (args.freq * 0.8, args.freq * 1.2)
        model_kwargs: dict[str, Any] = {"start_frequency": lo, "stop_frequency": hi}
        f0 = (lo + hi) / 2
    else:
        f0 = args.freq
        lo, hi = args.band or (f0 * 0.8, f0 * 1.2)
        model_kwargs = {"frequency": f0}

    t0 = time.time()
    hfss = Hfss(
        project=str(out / f"{args.model}.aedt"),
        design=args.model,
        solution_type="Modal",
        version=args.aedt,
        non_graphical=True,
        new_desktop=True,
        student_version=False,
        remove_lock=True,
    )
    result: dict[str, Any] = {
        "model": args.model,
        "pyaedt": core.__version__,
        "aedt": hfss.desktop_class.aedt_version_id,
        "f0_ghz": f0,
    }
    try:
        hfss.modeler.model_units = "mm"
        ant = hfss.add_from_toolkit(
            cls,
            draw=True,
            frequency_unit="GHz",
            length_unit="mm",
            outer_boundary="Radiation",
            **model_kwargs,
        )
        result["excitations"] = sorted(ant.excitations)
        result["synthesis_mm"] = {
            k: round(float(p.value), 3)
            for k, p in vars(ant.synthesis_parameters).items()
            if not k.startswith("_") and isinstance(getattr(p, "value", None), int | float)
        }
        setup = hfss.create_setup("Setup1")
        setup.props["Frequency"] = f"{f0}GHz"
        setup.props["MaximumPasses"] = 12
        setup.props["MaxDeltaS"] = 0.02
        setup.update()
        setup.create_frequency_sweep(
            unit="GHz",
            name="Sweep",
            start_frequency=lo,
            stop_frequency=hi,
            sweep_type="Interpolating",
        )
        hfss.save_project()
        t1 = time.time()
        result["analyze_ok"] = bool(hfss.analyze(cores=args.cores))
        result["solve_s"] = round(time.time() - t1, 1)
        n_ports = max(1, len(result["excitations"]))
        snp = hfss.export_touchstone(
            setup="Setup1", sweep="Sweep", output_file=str(out / f"result.s{n_ports}p")
        )
        if not snp:
            raise RuntimeError("HFSS exported no Touchstone file")
        result["touchstone"] = str(snp)
        if len(result["excitations"]) == 1:
            freq, s11 = read_touchstone(Path(snp))
            db = s11_db(s11)
            i = int(db.argmin())
            f_min = float(freq[i])
            result["s11_min_db"] = round(float(db[i]), 2)
            result["f_s11_min_ghz"] = round(f_min / 1e9 if f_min > 1e3 else f_min, 4)
    finally:
        hfss.save_project()
        hfss.release_desktop(close_projects=True, close_desktop=True)
    result["total_s"] = round(time.time() - t0, 1)
    (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result.get("analyze_ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
