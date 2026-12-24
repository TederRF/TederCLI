"""Check saved benchmark evidence and render figures without a solver."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np

from antenna_cli.analysis.metrics import read_touchstone, s11_db
from antenna_cli.analysis.preview import render_design
from antenna_cli.design import create_design
from antenna_cli.schemas import Design, Spec
from antenna_cli.service import load_outline

matplotlib.use("Agg")


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def trace(path: Path) -> tuple[Any, Any]:
    freq, values = read_touchstone(path)
    if (
        len(freq) < 2
        or not np.isfinite(freq).all()
        or not np.isfinite(values).all()
        or not np.all(np.diff(freq) > 0)
        or np.max(np.abs(values)) > 1.01
    ):
        raise ValueError(f"Invalid passive one-port frequency data in {path}")
    return freq, s11_db(values)


def render(data: Path, output: Path) -> None:
    from matplotlib import pyplot as plt

    manifest = load(data / "manifest.json")
    hashes = {row["path"]: row["sha256"] for row in manifest["artifacts"]}
    for name in ("design.json", "results.s1p", "metrics.json"):
        digest = hashlib.sha256((data / name).read_bytes()).hexdigest()
        if digest != hashes[name]:
            raise ValueError(f"HFSS artifact hash mismatch for {name}")
    design = Design.model_validate(load(data / "design.json"))
    freq, db = trace(data / "results.s1p")
    metrics = load(data / "metrics.json")
    if not np.isclose(freq[np.argmin(db)], metrics["f0_ghz"]):
        raise ValueError("HFSS resonance does not match the published evidence")
    output.mkdir(parents=True, exist_ok=True)
    render_design(design, output / "patch.png")
    fig, ax = plt.subplots(figsize=(8, 4), layout="constrained")
    ax.plot(freq, db, color="#006b63", label="HFSS 2024.1")
    run = load(data / "openems-run.json")
    if run["design_sha256"] != hashes["design.json"]:
        raise ValueError("openEMS model input does not match the archived patch")
    if run["status"] == "completed":
        for name in ("openems.s1p", "setup.xml"):
            if hashlib.sha256((data / name).read_bytes()).hexdigest() != run["artifacts"][name]:
                raise ValueError(f"openEMS artifact hash mismatch for {name}")
        open_freq, open_db = trace(data / "openems.s1p")
        ax.plot(open_freq, open_db, color="#365b97", label=run["solver"])
    ax.axvline(design.spec.freq_ghz, color="#a15c18", linestyle=":", label="Target")
    ax.axhline(-10, color="#63747b", linewidth=0.8, linestyle="--")
    ax.scatter(metrics["f0_ghz"], np.min(db), color="#006b63", zorder=4)
    ax.set(xlabel="Frequency (GHz)", ylabel="S11 (dB)", title="Rectangular patch | FR-4")
    ax.grid(alpha=0.2)
    ax.legend()
    fig.savefig(output / "patch-s11.png", dpi=150)
    plt.close(fig)


def render_study(data: Path, output: Path) -> None:
    """Verify archived sensitivity traces and plot the mesh series."""
    from matplotlib import pyplot as plt

    directory = data / "study"
    study = load(directory / "study.json")
    if study["design_sha256"] != hashlib.sha256((data / "design.json").read_bytes()).hexdigest():
        raise ValueError("openEMS study design hash mismatch")
    fig, ax = plt.subplots(figsize=(8, 4), layout="constrained")
    for name, case in study["cases"].items():
        if case["status"] == "incomplete":
            continue
        for artifact in ("openems.s1p", "setup.xml"):
            file = directory / name / artifact
            if hashlib.sha256(file.read_bytes()).hexdigest() != case["artifacts"][artifact]:
                raise ValueError(f"openEMS study artifact hash mismatch: {name}/{artifact}")
        f, db = trace(directory / name / "openems.s1p")
        if not np.isclose(f[np.argmin(db)], case["f0_ghz"]):
            raise ValueError(f"openEMS study resonance mismatch: {name}")
        if case["args"][0] == "--mesh-mm":
            ax.plot(f, db, label=f"{case['args'][1]} mm max cell")
    f, db = trace(data / "results.s1p")
    ax.plot(f, db, color="#222222", linestyle="--", label="HFSS reference")
    ax.axvline(2.45, color="#805326", linewidth=1, linestyle=":", label="2.45 GHz target")
    ax.set(xlim=(2.15, 2.65), xlabel="Frequency (GHz)", ylabel="S11 (dB)")
    ax.grid(alpha=0.2)
    ax.legend(ncols=2)
    fig.savefig(output / "patch-refinement.png", dpi=150)
    plt.close(fig)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=root / "docs/benchmarks/data/patch")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--gallery", action="store_true", help="Also draw nominal family examples")
    args = parser.parse_args()
    render(args.data, args.out)
    if (args.data / "study" / "study.json").is_file():
        render_study(args.data, args.out)
    if args.gallery:
        goldens = root / "tests/golden/families"
        for family in ("dipole-printed", "image-ground-cut"):
            case = load(goldens / f"{family}.json")
            outline = load_outline(goldens / case["image"]) if case["image"] else None
            design = create_design(
                Spec.model_validate(case["spec"]), family_id=family, outline=outline
            ).design
            render_design(design, args.out / f"{family}.png")


if __name__ == "__main__":
    main()
