"""Developer smoke test: drive the real CLI as subprocesses and print exit codes + summaries.

Usage (workspace root): powershell -File antenna-cli\\scripts\\run.ps1 antenna-cli\\scripts\\smoke.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path.cwd() / "tmp" / "smoke"
HOME = ROOT / "home"


def cli(*args: str) -> tuple[int, dict]:
    env = {**os.environ, "ANTENNA_HOME": str(HOME)}
    p = subprocess.run(  # noqa: S603 - fixed argv
        [sys.executable, "-m", "antenna_cli", "--json", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    try:
        data = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
    except json.JSONDecodeError:
        data = {"raw": p.stdout[-500:], "stderr": p.stderr[-800:]}
    if not data:
        data = {"stderr": p.stderr[-800:]}
    return p.returncode, data


def show(label: str, code: int, data: dict, keys: list[str] | None = None) -> None:
    view = {k: data.get(k) for k in keys} if keys else data
    print(f"--- {label}: exit={code}")
    print(json.dumps(view, default=str)[:900])


def main() -> None:
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True)
    img = Image.new("RGB", (300, 300), "white")
    d = ImageDraw.Draw(img)
    d.ellipse((90, 20, 210, 140), fill="black")
    for x in (95, 135, 175):
        d.rectangle((x, 120, x + 28, 285), fill="black")
    octo = ROOT / "octo.png"
    img.save(octo)

    show("recommend", *cli("recommend", "--freq", "2.45", "--size", "40x40"))
    show(
        "synth patch",
        *cli("synth", "--freq", "2.45", "--substrate", "fr4", "--family", "patch-rect"),
    )
    show(
        "size too small",
        *cli(
            "design",
            "new",
            "--freq",
            "2.45",
            "--size",
            "20x20",
            "--family",
            "patch-rect",
            "--out",
            str(ROOT / "x.json"),
        ),
        ["error"],
    )
    show("image trace", *cli("image", "trace", str(octo), "--out", str(ROOT / "octo_outline.json")))
    code, data = cli(
        "design",
        "new",
        "--freq",
        "2.45",
        "--size",
        "60x60",
        "--substrate",
        "fr4",
        "--image",
        str(ROOT / "octo_outline.json"),
        "--out",
        str(ROOT / "octo_design.json"),
    )
    show("design new (image)", code, data, ["name", "family", "board_mm", "drc_ok", "mesh"])
    show(
        "design validate",
        *cli("design", "validate", str(ROOT / "octo_design.json")),
        ["design", "mesh"],
    )
    code, data = cli("sim", "submit", str(ROOT / "octo_design.json"), "--engine", "fake", "--wait")
    show("sim submit --wait", code, data)
    job = data["job"]["id"]
    show("sim results", *cli("sim", "results", job), ["metrics", "verdict"])
    show("analyze plot", *cli("analyze", "plot", job, "--kind", "s11"))
    show("analyze smith", *cli("analyze", "plot", job, "--kind", "smith", "--format", "svg"))
    show(
        "export fab (refused, fake)",
        *cli("export", "fab", job, "--out", str(ROOT / "fab_refused")),
        ["error"],
    )
    code, data = cli(
        "create",
        "--image",
        str(octo),
        "--freq",
        "2.45",
        "--size",
        "60x60",
        "--substrate",
        "fr4",
        "--engine",
        "fake",
        "--out",
        str(ROOT / "create"),
        "--export-fab",
        "--allow-unsimulated",
    )
    show(
        "create (fake)",
        code,
        {
            "passed": data.get("tune", {}).get("passed"),
            "reason": data.get("tune", {}).get("reason"),
            "iterations": data.get("tune", {}).get("iterations"),
            "fab": data.get("fab", {}).get("files"),
            "error": data.get("error"),
        },
    )
    show("runs best", *cli("runs", "best", "--target", "2.45"))
    show("jobs list", *cli("jobs", "list", "--limit", "3"), None)
    show("unknown job", *cli("sim", "status", "nope"), ["error"])


if __name__ == "__main__":
    main()
