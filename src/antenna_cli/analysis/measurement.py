"""Reference impedance normalization and one-port trace correlation."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..errors import invalid
from ..manifest import sha256_file
from .metrics import s11_db

Band = tuple[float, float]


@dataclass(frozen=True)
class Trace:
    freq: NDArray[np.float64]
    reflection: NDArray[np.complex128]
    original_ohm: float
    sha256: str


def read_trace(path: Path) -> Trace:
    """Load one-port Touchstone and normalize to a real 50 ohm reference."""
    try:
        rf = importlib.import_module("skrf")
    except ImportError as exc:
        raise invalid(
            'install the measurement extra with pip install "tedercli[measurement]"',
            "MEASUREMENT_DEPENDENCY",
        ) from exc
    try:
        network = rf.Network(str(path))
        freq = np.asarray(network.f, dtype=np.float64) / 1e9
        z0 = np.asarray(network.z0)
        if (
            network.nports != 1
            or len(freq) < 2
            or not np.isfinite(freq).all()
            or np.any(freq <= 0)
            or np.any(np.diff(freq) <= 0)
            or not np.isfinite(network.s).all()
            or not np.isfinite(z0).all()
            or np.any(z0.imag != 0)
            or np.any(z0.real <= 0)
            or not np.all(z0 == z0[0, 0])
        ):
            raise ValueError(
                "expected finite one-port data, increasing frequencies and a constant real impedance"
            )
        original_ohm = float(z0[0, 0].real)
        if original_ohm != 50:
            network.renormalize(50)
        reflection = np.asarray(network.s[:, 0, 0], dtype=np.complex128)
        if not np.isfinite(reflection).all():
            raise ValueError("renormalization produced non-finite values")
        return Trace(freq, reflection, original_ohm, sha256_file(path))
    except (OSError, TypeError, ValueError, IndexError, KeyError, np.linalg.LinAlgError) as exc:
        raise invalid(f"invalid Touchstone file {path.name}: {exc}", "BAD_SPARAMS") from exc


def parse_band(value: str) -> Band:
    try:
        low, high = (float(part) for part in value.split(":"))
    except ValueError as exc:
        raise invalid("band must be START:STOP in GHz", "BAD_BAND") from exc
    if not (np.isfinite([low, high]).all() and 0 < low < high):
        raise invalid("band must have two increasing positive frequencies", "BAD_BAND")
    return low, high


def interpolate(trace: Trace, grid: NDArray[np.float64]) -> NDArray[np.complex128]:
    """Interpolate complex reflection without extrapolation."""
    if np.min(grid) < trace.freq[0] or np.max(grid) > trace.freq[-1]:
        raise invalid("requested frequencies exceed the data range", "INSUFFICIENT_BAND")
    return np.asarray(
        np.interp(grid, trace.freq, trace.reflection.real)
        + 1j * np.interp(grid, trace.freq, trace.reflection.imag)
    )


def _summary(trace: Trace, low: float, high: float, target: float) -> dict[str, Any]:
    selected = (trace.freq >= low) & (trace.freq <= high)
    freq = trace.freq[selected]
    db = s11_db(trace.reflection[selected])
    out: dict[str, Any] = {
        "f0_ghz": None,
        "s11_at_f0_db": None,
        "bandwidth_mhz": None,
        "bandwidth_edges_ghz": None,
        "bandwidth_status": "indeterminate",
        "s11_at_target_db": None,
        "original_reference_ohm": trace.original_ohm,
        "sha256": trace.sha256,
        "resonance_status": "insufficient_samples",
    }
    if low <= target <= high:
        out["s11_at_target_db"] = float(s11_db(interpolate(trace, np.array([target])))[0])
    if len(freq) < 3:
        return out
    index = int(np.argmin(db))
    if index in (0, len(db) - 1) or db[index] >= min(db[index - 1], db[index + 1]):
        out["resonance_status"] = "no_interior_minimum"
        return out
    out.update(f0_ghz=float(freq[index]), s11_at_f0_db=float(db[index]), resonance_status="ok")
    if db[index] > -10:
        out["bandwidth_mhz"] = 0.0
        out["bandwidth_status"] = "no_minus_10db_band"
        return out
    left, right = index, index
    while left > 0 and db[left - 1] <= -10:
        left -= 1
    while right + 1 < len(db) and db[right + 1] <= -10:
        right += 1
    if left > 0 and right < len(db) - 1:
        lo = float(np.interp(-10, db[left - 1 : left + 1][::-1], freq[left - 1 : left + 1][::-1]))
        hi = float(np.interp(-10, db[right : right + 2], freq[right : right + 2]))
        out.update(
            bandwidth_mhz=(hi - lo) * 1000, bandwidth_edges_ghz=[lo, hi], bandwidth_status="ok"
        )
    else:
        out["bandwidth_status"] = "crossing_outside_sampled_band"
    return out


def compare_traces(
    simulated: Trace,
    measured: Trace,
    *,
    target: float,
    band: Band | None = None,
    reference_plane: str | None = None,
) -> dict[str, Any]:
    """Compare native trace metrics and RMS deviation on a shared frequency grid."""
    if not np.isfinite(target) or target <= 0:
        raise invalid("target frequency must be finite and positive", "BAD_TARGET")
    start, stop = band or (0, float("inf"))
    low = max(start, simulated.freq[0], measured.freq[0])
    high = min(stop, simulated.freq[-1], measured.freq[-1])
    if high <= low:
        raise invalid(
            "traces have no overlapping frequency interval in the requested band", "NO_OVERLAP"
        )
    # Equal frequency steps give equal weight per GHz even for adaptive VNA sweeps.
    count = max(2, int(np.count_nonzero((simulated.freq >= low) & (simulated.freq <= high))))
    grid = np.linspace(low, high, count)
    error = s11_db(interpolate(simulated, grid)) - s11_db(interpolate(measured, grid))
    sim = _summary(simulated, low, high, target)
    meas = _summary(measured, low, high, target)
    fs, fm = sim["f0_ghz"], meas["f0_ghz"]
    bs, bm = sim["bandwidth_mhz"], meas["bandwidth_mhz"]
    plane = reference_plane.strip() if reference_plane else None
    return {
        "comparison_band_ghz": [float(low), float(high)],
        "requested_band_ghz": list(band) if band else None,
        "covers_requested_band": bool(low == start and high == stop) if band else None,
        "target_ghz": target,
        "reference_ohm": 50,
        "declared_reference_plane": plane or None,
        "evidence": "declared_reference_plane" if plane else "exploratory",
        "simulated_trace": sim,
        "measured_trace": meas,
        "f0_sim_ghz": fs,
        "f0_measured_ghz": fm,
        "delta_f0_mhz": (fs - fm) * 1000 if fs is not None and fm is not None else None,
        "delta_bandwidth_mhz": bs - bm if bs is not None and bm is not None else None,
        "rms_s11_error_db": float(np.sqrt(np.mean(error**2))),
        "points": count,
    }
