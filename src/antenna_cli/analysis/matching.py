"""Rank finite-Q two-element L networks over an exported antenna trace."""

from __future__ import annotations

from typing import Any

import numpy as np

from ..errors import invalid
from .measurement import Band, Trace, interpolate
from .metrics import s11_db

_E24 = np.array(
    [
        1,
        1.1,
        1.2,
        1.3,
        1.5,
        1.6,
        1.8,
        2,
        2.2,
        2.4,
        2.7,
        3,
        3.3,
        3.6,
        3.9,
        4.3,
        4.7,
        5.1,
        5.6,
        6.2,
        6.8,
        7.5,
        8.2,
        9.1,
    ]
)


def rank_matches(
    trace: Trace, band: Band, *, q_l: float = 40, q_c: float = 100, limit: int = 5
) -> dict[str, Any]:
    """Evaluate both element orders and both L/C assignments on the requested band."""
    lo, hi = band
    if not np.isfinite([lo, hi, q_l, q_c]).all() or not (0 < lo < hi and q_l > 0 and q_c > 0):
        raise invalid(
            "matching requires an increasing band and positive component Q", "BAD_MATCH_INPUT"
        )
    interior = trace.freq[(trace.freq > lo) & (trace.freq < hi)]
    if len(interior) < 2:
        raise invalid("matching band needs at least two interior RF samples", "INSUFFICIENT_BAND")
    freq = np.r_[lo, interior, hi]
    gamma = interpolate(trace, freq)
    if np.any(np.abs(gamma) > 1 + 1e-6) or np.all(np.abs(gamma) >= 1 - 1e-9):
        raise invalid(
            "matching requires a passive load that absorbs power in-band", "BAD_MATCH_LOAD"
        )
    omega = 2 * np.pi * freq * 1e9
    voltage = 1 + gamma
    current = (1 - gamma) / 50
    load_power = np.real(voltage * current.conj())
    inductors = [
        (float(v), omega * v) for v in np.r_[np.outer([1e-10, 1e-9, 1e-8], _E24).ravel(), 1e-7]
    ]
    capacitors = [
        (float(v), -1 / (omega * v))
        for v in np.r_[np.outer([1e-13, 1e-12, 1e-11], _E24).ravel(), 1e-10]
    ]
    rows: list[dict[str, Any]] = []
    for inductance, xl in inductors:
        zl = xl / q_l + 1j * xl
        for capacitance, xc in capacitors:
            zc = -xc / q_c + 1j * xc
            for series_kind, series, shunt in (("L", zl, zc), ("C", zc, zl)):
                for load_side in (True, False):
                    if load_side:
                        i_in = current + voltage / shunt
                        v_in = voltage + series * i_in
                    else:
                        v_in = voltage + series * current
                        i_in = current + v_in / shunt
                    reflection = (v_in - 50 * i_in) / (v_in + 50 * i_in)
                    accepted = np.real(v_in * i_in.conj())
                    efficiency = np.divide(
                        load_power, accepted, out=np.zeros_like(accepted), where=accepted > 0
                    )
                    loss = -10 * np.log10(np.clip(efficiency, 1e-15, 1))
                    rows.append(
                        {
                            "series": series_kind,
                            "shunt_location": "load" if load_side else "source",
                            "inductance_nh": round(inductance * 1e9, 6),
                            "capacitance_pf": round(capacitance * 1e12, 6),
                            "worst_s11_db": float(np.max(s11_db(reflection))),
                            "worst_dissipation_db": float(np.max(loss)),
                        }
                    )
    rows.sort(key=lambda row: (row["worst_s11_db"], row["worst_dissipation_db"]))
    bare = float(np.max(s11_db(gamma)))
    return {
        "band_ghz": list(band),
        "reference_ohm": 50,
        "load_sha256": trace.sha256,
        "samples": len(freq),
        "q_l": q_l,
        "q_c": q_c,
        "unmatched_worst_s11_db": bare,
        "candidates_evaluated": len(rows),
        "candidates": [row for row in rows if row["worst_s11_db"] < bare][:limit],
        "model": "E24 lumped elements with constant Q; excludes layout and self-resonance",
    }
