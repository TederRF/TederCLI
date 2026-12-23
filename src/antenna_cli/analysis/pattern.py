"""Far-field pattern summaries: peak directivity/gain, front-to-back and beamwidths."""

from __future__ import annotations

from typing import Any

import numpy as np
from numpy.typing import NDArray

FloatArr = NDArray[np.float64]


def _db(x: FloatArr | float) -> FloatArr:
    return np.asarray(10 * np.log10(np.maximum(np.asarray(x, dtype=float), 1e-12)), dtype=float)


def _peak(values: FloatArr) -> tuple[float, int, int]:
    idx = np.unravel_index(int(np.argmax(values)), values.shape)
    return float(values[idx]), int(idx[0]), int(idx[1])


def hpbw_deg(angles_deg: FloatArr, cut_db: FloatArr, *, periodic: bool = True) -> float | None:
    """Half-power beamwidth of one cut, linearly interpolated.

    `angles_deg` must be evenly spaced (1-D). When `periodic=True` (e.g. phi 0..360),
    the search wraps around the seam; when `periodic=False` (e.g. theta 0..180), it stops
    at the boundaries instead of wrapping across zenith/nadir.
    """
    a = np.asarray(angles_deg, dtype=float)
    v = np.asarray(cut_db, dtype=float)
    if a.ndim != 1 or a.size != v.size or a.size < 3 or not np.all(np.isfinite(v)):
        return None
    step = float(np.median(np.diff(a)))
    if step <= 0:
        return None
    peak_idx = int(np.argmax(v))
    threshold = v[peak_idx] - 3.0103
    n = a.size
    left = right = 0.0
    for direction, sign in ((-1, -1.0), (1, 1.0)):
        prev_v = v[peak_idx]
        dist = 0.0
        for k in range(1, n):
            j_raw = peak_idx + direction * k
            if periodic:
                j = j_raw % n
            elif not 0 <= j_raw < n:
                break
            else:
                j = j_raw
            dist += step
            if v[j] <= threshold:
                frac = (prev_v - threshold) / (prev_v - v[j]) if prev_v > v[j] else 0.0
                if sign < 0:
                    left = dist - step + frac * step
                else:
                    right = dist - step + frac * step
                break
            prev_v = v[j]
    width = left + right
    if width <= 0 or width > (a[-1] - a[0] + step):
        return None
    return width


def pattern_summary(
    theta_deg: FloatArr,
    phi_deg: FloatArr,
    directivity: FloatArr,
    gain: FloatArr | None = None,
    realized: FloatArr | None = None,
) -> dict[str, Any]:
    """Peak values, efficiencies, front/back and principal-plane beamwidths.

    Arrays are (phi, theta) linear units on a regular grid. Peaks are found on the same
    angular sample, so directivity = gain + radiation-efficiency loss stays consistent.
    """
    d = np.asarray(directivity, dtype=float)
    g = d if gain is None else np.asarray(gain, dtype=float)
    r = g if realized is None else np.asarray(realized, dtype=float)
    if d.shape != g.shape or d.shape != r.shape or d.ndim != 2:
        raise ValueError("far-field arrays must share a (phi, theta) shape")
    d_peak, _, _ = _peak(d)
    g_peak, _, _ = _peak(g)
    r_peak, _, _ = _peak(r)
    d_db = _db(d)
    d_peak_db, ip, it = _peak(d_db)
    back_db = float(d_db[ip, (it + d.shape[1] // 2) % d.shape[1]])
    theta = np.asarray(theta_deg, dtype=float)
    phi = np.asarray(phi_deg, dtype=float)
    return {
        "directivity_dbi": d_peak_db,
        "gain_dbi": float(_db(g_peak)),
        "realized_gain_dbi": float(_db(r_peak)),
        "radiation_efficiency": float(np.clip(g_peak / d_peak, 0.0, 1.0)) if d_peak > 0 else None,
        "total_efficiency": float(np.clip(r_peak / d_peak, 0.0, 1.0)) if d_peak > 0 else None,
        "front_to_back_db": d_peak_db - back_db,
        "hpbw_e_deg": hpbw_deg(theta, d_db[ip, :], periodic=False),
        "hpbw_h_deg": hpbw_deg(phi, d_db[:, it], periodic=True),
        "peak_theta_deg": float(theta[it]),
        "peak_phi_deg": float(phi[ip]),
    }
