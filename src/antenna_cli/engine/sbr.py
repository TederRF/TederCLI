"""SBR+ installed-performance setup (C11, licence-gated).

This path is only reachable after the F1 probe reports SBR+ available. It builds an SBR+
project from the solved element's far-field file. Acceptance on a real SBR+ licence is
still pending; HFSS alone cannot run it.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..errors import invalid
from ..profile import SolverProfile
from .hfss import HfssSolver


def installed_performance(
    *,
    platform: Path,
    ffd: Path,
    out: Path,
    profile: SolverProfile,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Create an SBR+ project with a platform and a file-based antenna."""
    say = log or (lambda _m: None)
    if not ffd.is_file():
        raise invalid(f"far-field file {ffd} does not exist", "FFD_NOT_FOUND")
    if not platform.is_file():
        raise invalid(f"platform file {platform} does not exist", "PLATFORM_NOT_FOUND")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    solver = HfssSolver(profile, solution_type="SBR+")
    app = solver.open(out, out.parent)
    try:
        app.modeler.import_3d_cad(str(platform))
        antenna = app.create_sbr_file_based_antenna(far_field_data=str(ffd), name="Element")
        app.save_project()
        say(f"SBR+ project saved: {out}")
        return {
            "project": str(out),
            "antenna": getattr(antenna, "name", "Element"),
            "platform": str(platform),
            "far_field": str(ffd),
            "note": "set up the SBR+ sweep in AEDT; automated solve is pending an SBR+ licence",
        }
    finally:
        app.release_desktop(close_projects=True, close_desktop=True)
