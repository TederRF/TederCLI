"""Deterministic plots (PNG or SVG). Requires matplotlib (`pip install antenna-cli[plot]`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from ..errors import AntennaError, ExitCode, invalid
from .metrics import read_touchstone, s11_db


def _plt() -> Any:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise AntennaError(
            "plots need matplotlib: pip install antenna-cli[plot]",
            code=ExitCode.INVALID_INPUT,
            subcode="MISSING_DEPENDENCY",
        ) from exc
    matplotlib.rcParams["svg.hashsalt"] = "antenna-cli"
    matplotlib.rcParams["svg.fonttype"] = "none"
    return plt


def _save(fig: Any, out: Path) -> Path:
    suffix = out.suffix.lower()
    if suffix not in (".png", ".svg"):
        raise invalid("plot output must end in .png or .svg", "BAD_PLOT_FORMAT")
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {"Software": None} if suffix == ".png" else {"Date": None}
    fig.savefig(out, format=suffix[1:], dpi=150, metadata=meta)
    return out


def plot_s11(
    run_dir: Path, out: Path, *, target_ghz: float | None = None, threshold_db: float = -10.0
) -> Path:
    plt = _plt()
    freq, s11 = read_touchstone(run_dir / "results.s1p")
    fig, ax = plt.subplots(figsize=(6, 3.6))
    ax.plot(freq, s11_db(s11), lw=1.5)
    ax.axhline(threshold_db, color="gray", ls="--", lw=0.8, label=f"{threshold_db:g} dB")
    if target_ghz:
        ax.axvline(target_ghz, color="tab:red", ls=":", lw=0.8, label=f"target {target_ghz:g} GHz")
    ax.set_xlabel("Frequency (GHz)")
    ax.set_ylabel("S11 (dB)")
    ax.grid(alpha=0.3)
    ax.legend(loc="lower right")
    fig.tight_layout()
    _save(fig, out)
    plt.close(fig)
    return out


def plot_smith(run_dir: Path, out: Path) -> Path:
    plt = _plt()
    _, s11 = read_touchstone(run_dir / "results.s1p")
    fig, ax = plt.subplots(figsize=(4.6, 4.6))
    t = np.linspace(0, 2 * np.pi, 361)
    ax.plot(np.cos(t), np.sin(t), color="black", lw=0.8)
    for r in (0.2, 0.5, 1, 2, 5):  # constant-resistance circles (normalized)
        c, rad = r / (1 + r), 1 / (1 + r)
        ax.plot(c + rad * np.cos(t), rad * np.sin(t), color="gray", lw=0.4)
    for x in (0.2, 0.5, 1, 2, 5):  # constant-reactance arcs
        for sign in (1, -1):
            cx, cy, rad = 1.0, sign / x, 1 / x
            tt = np.linspace(0, 2 * np.pi, 721)
            px, py = cx + rad * np.cos(tt), cy + rad * np.sin(tt)
            keep = px**2 + py**2 <= 1.0001
            ax.plot(px[keep], py[keep], color="gray", lw=0.4)
    ax.plot(s11.real, s11.imag, color="tab:blue", lw=1.5)
    ax.plot(s11.real[0], s11.imag[0], "o", color="tab:green", ms=4)
    ax.set_aspect("equal")
    ax.set_xlim(-1.05, 1.05)
    ax.set_ylim(-1.05, 1.05)
    ax.axis("off")
    fig.tight_layout()
    _save(fig, out)
    plt.close(fig)
    return out


def _load_farfield(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "farfield.json"
    if not path.exists():
        raise AntennaError(
            "this run has no far-field data (re-run with --farfield on the hfss engine)",
            code=ExitCode.NOT_FOUND,
            subcode="NO_FARFIELD",
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def plot_pattern_2d(run_dir: Path, out: Path) -> Path:
    plt = _plt()
    data = _load_farfield(run_dir)
    cuts = data.get("cuts", {})
    if not cuts:
        raise AntennaError(
            "far-field file has no 2D cuts", code=ExitCode.NOT_FOUND, subcode="NO_FARFIELD"
        )
    fig, ax = plt.subplots(subplot_kw={"projection": "polar"}, figsize=(5, 5))
    for name, cut in cuts.items():
        ax.plot(np.deg2rad(cut["theta_deg"]), cut["gain_dbi"], label=name)
    ax.set_theta_zero_location("N")
    ax.legend(loc="lower right", fontsize=7)
    fig.tight_layout()
    _save(fig, out)
    plt.close(fig)
    return out


def plot_pattern_3d(run_dir: Path, out: Path) -> Path:
    plt = _plt()
    data = _load_farfield(run_dir)
    grid = data.get("grid")
    if not grid:
        raise AntennaError(
            "far-field file has no 3D grid", code=ExitCode.NOT_FOUND, subcode="NO_FARFIELD"
        )
    theta = np.deg2rad(np.array(grid["theta_deg"], dtype=float))
    phi = np.deg2rad(np.array(grid["phi_deg"], dtype=float))
    gain = np.array(grid["gain_dbi"], dtype=float)  # shape (phi, theta)
    r = np.clip(gain - gain.min(), 0, None)
    tt, pp = np.meshgrid(theta, phi)
    x, y, z = r * np.sin(tt) * np.cos(pp), r * np.sin(tt) * np.sin(pp), r * np.cos(tt)
    fig = plt.figure(figsize=(5.5, 5))
    ax = fig.add_subplot(projection="3d")
    ax.plot_surface(x, y, z, cmap="viridis", linewidth=0)
    ax.set_box_aspect((1, 1, 1))
    fig.tight_layout()
    _save(fig, out)
    plt.close(fig)
    return out
