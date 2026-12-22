"""Smoke test for a base install (`pip install antenna-cli`, no extras).

Runs the installed `antenna` entry point the way a user would, with no Ansys install and
none of the optional extras (PyAEDT, matplotlib, MCP, optuna, fab writers). Every step is
a command that needs no solver and must succeed offline; a failure means the base install
grew a hidden dependency. Solving commands are tested on a licensed HFSS machine.

Usage: python scripts/smoke_install.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def antenna_exe() -> str:
    found = shutil.which("antenna")
    if not found:
        sys.exit("smoke: `antenna` entry point is not on PATH; install the package first")
    return found


def run(exe: str, home: Path, *args: str) -> dict:
    cmd = [exe, "--json", "--home", str(home), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)  # noqa: S603
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
    payload = json.loads(lines[-1]) if lines else {}
    if proc.returncode != 0 or not payload.get("ok", False):
        print(proc.stdout, proc.stderr, sep="\n", file=sys.stderr)
        sys.exit(f"smoke: `antenna {' '.join(args)}` failed (exit {proc.returncode})")
    print(f"ok  antenna {' '.join(args)}")
    return payload


def main() -> None:
    exe = antenna_exe()
    version = subprocess.run(  # noqa: S603
        [exe, "--version"], capture_output=True, text=True, check=True, timeout=60
    ).stdout.strip()
    print(f"ok  {version}")
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        os.environ["ANTENNA_HOME"] = str(home)
        families = run(exe, home, "families", "list")["families"]
        assert any(f["id"] == "patch-rect" and f["supported"] for f in families)
        run(exe, home, "kb", "show", "substrates", "fr4")
        run(exe, home, "recommend", "--freq", "2.45", "--size", "60x60")
        design = Path(tmp) / "patch.json"
        run(
            exe,
            home,
            "design",
            "new",
            "--freq",
            "2.45",
            "--size",
            "60x60",
            "--substrate",
            "fr4",
            "--family",
            "patch-rect",
            "--out",
            str(design),
        )
        run(exe, home, "design", "validate", str(design))
        run(exe, home, "validate", str(design))
        run(exe, home, "explain", "patch-rect", "--freq", "2.45")
        run(exe, home, "bench", "--list")
    print("smoke: base install OK")


if __name__ == "__main__":
    main()
