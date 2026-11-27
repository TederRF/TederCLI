"""Isolated HFSS solve process: `python -m antenna_cli.engine.hfss_runner <run_dir> [--fine] [--farfield]`.

Reads `design.json` from the run directory and writes exactly one of:
* `solve_result.json` on success, or
* `solve_error.json` with a stable sub-code on a handled failure.

The parent (`HfssEngine`) owns timeouts and cancellation; this process only solves.
"""

from __future__ import annotations

import argparse
import sys
import time
import traceback
from pathlib import Path

from ..errors import AntennaError
from ..schemas import Design
from . import aedt_session as sess
from .hfss import ERROR_FILE, RESULT_FILE, HfssSolver, result_to_json

FORBID_ENV = "ANTENNA_FORBID_REAL_HFSS"


def _log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="antenna_cli.engine.hfss_runner")
    p.add_argument("run_dir", type=Path)
    p.add_argument("--fine", action="store_true")
    p.add_argument("--farfield", action="store_true")
    a = p.parse_args(argv)
    run_dir: Path = a.run_dir.resolve()
    if sess.env_flag(FORBID_ENV):
        # Safety net for the test suite: a real AEDT launch needs `pytest --run-hfss`.
        sess.write_json_atomic(
            run_dir / ERROR_FILE,
            {
                "message": f"real HFSS solves are disabled ({FORBID_ENV}=1)",
                "exit_code": 4,
                "subcode": "HFSS_FORBIDDEN",
                "details": {},
            },
        )
        return 4
    try:
        design = Design.model_validate_json((run_dir / "design.json").read_text(encoding="utf-8"))
        res = HfssSolver().run(design, run_dir, farfield=a.farfield, fine=a.fine, log=_log)
        sess.write_json_atomic(run_dir / RESULT_FILE, result_to_json(res))
        return 0
    except AntennaError as exc:
        _log(f"error {exc.subcode}: {exc.message}")
        sess.write_json_atomic(run_dir / ERROR_FILE, exc.to_dict()["error"])
        return int(exc.code)
    except Exception as exc:
        text = f"{type(exc).__name__}: {exc}"
        _log(traceback.format_exc())
        sess.write_json_atomic(
            run_dir / ERROR_FILE,
            {
                "message": f"unexpected HFSS error: {text}",
                "exit_code": 4,
                "subcode": sess.classify(text, "UNEXPECTED"),
                "details": {},
            },
        )
        return 4


if __name__ == "__main__":
    sys.exit(main())
