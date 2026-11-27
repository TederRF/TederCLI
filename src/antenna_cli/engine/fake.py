"""Synthetic test engine. NOT an electromagnetic solver.

It evaluates a parallel-resonance model around the family's analytic `f0_model` with a
hidden, deterministic bias, so the tuning loop has something realistic to converge on.
Everything it produces is labelled `engine: fake` and `simulated: false`.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np

from .. import kb
from ..families import get_family
from ..schemas import Design
from .base import Engine, SolveResult

# Hidden "physics" the tuner must discover.
F0_BIAS = -0.04  # resonance sits 4 % below the analytic model
MATCH_OPTIMUM = 1.25  # best matching knob value
Q_BY_CLASS = {
    "narrow": 25.0,
    "narrow_to_medium": 15.0,
    "medium": 10.0,
    "wide": 6.0,
    "very_wide": 3.0,
}
SWEEP_POINTS = 281
FAKE_MESH_ELEMENTS = 20_000


def response(freq_ghz: np.ndarray, f_res: float, q: float, r_ratio: float) -> np.ndarray:
    """S11 of a parallel RLC resonator of peak resistance 50 * r_ratio ohm."""
    z = 50.0 * r_ratio / (1 + 1j * q * (freq_ghz / f_res - f_res / freq_ghz))
    return np.asarray((z - 50.0) / (z + 50.0), dtype=np.complex128)


class FakeEngine(Engine):
    name = "fake"
    simulated = False

    def solve(
        self,
        design: Design,
        run_dir: Path,
        *,
        farfield: bool,
        fine: bool = False,
        cancel: Callable[[], bool],
        log: Callable[[str], None],
    ) -> SolveResult:
        self.check_cancel(cancel)
        family = get_family(design.family)
        f_model = family.f0_model(design)
        f_res = f_model * (1 + F0_BIAS)
        match = float(design.params.get("match", 1.0))
        mismatch = abs(match - MATCH_OPTIMUM) / MATCH_OPTIMUM
        r_ratio = 1.0 + 4.0 * mismatch
        type_entry = kb.get_type(family.type_id)
        q = Q_BY_CLASS.get(type_entry.bandwidth_class, 10.0)
        lo, hi = design.spec.sweep_ghz()
        freq = np.linspace(lo, hi, SWEEP_POINTS)
        log(f"fake engine: f_res={f_res:.4f} GHz, R ratio={r_ratio:.3f}, Q={q:g}")
        self.check_cancel(cancel)
        return SolveResult(
            freq_ghz=freq,
            s11=response(freq, f_res, q, r_ratio),
            mesh_elements=FAKE_MESH_ELEMENTS,
            delta_s=0.01,
            notes=["synthetic response; not a simulation"],
        )
