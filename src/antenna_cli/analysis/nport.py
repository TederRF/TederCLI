"""N-port Touchstone I/O and multi-port metrics.

Touchstone 1.0 data lines carry the frequency followed by real/imaginary (or magnitude,
angle, or dB/angle) pairs in row-major S11, S21, ... order. Continuation lines are allowed.
Frequencies are returned in GHz and the S array has shape (n_ports, n_ports, n_freq).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..errors import invalid

FloatArr = NDArray[np.float64]
ComplexArr = NDArray[np.complex128]
_UNITS = {"HZ": 1.0, "KHZ": 1e3, "MHZ": 1e6, "GHZ": 1e9}


def read_touchstone_n(path: Path, n_ports: int) -> tuple[FloatArr, ComplexArr]:
    if n_ports < 1:
        raise invalid("n_ports must be at least 1", "BAD_SPARAMS")
    unit = 1e9
    fmt = "RI"
    records: list[list[float]] = []
    current: list[float] = []
    need = 1 + 2 * n_ports * n_ports
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("!")[0].strip()
        if not line:
            continue
        if line.startswith("#"):
            for token in line[1:].upper().split():
                unit = _UNITS.get(token, unit)
                if token in {"RI", "MA", "DB"}:
                    fmt = token
            continue
        values = [float(x) for x in line.split()]
        if not current:
            current = values
        else:
            current.extend(values)
        while len(current) >= need:
            records.append(current[:need])
            current = current[need:]
            if current and len(current) < need:
                # A continuation line for the next record is handled on the next iteration.
                pass
        if current and len(current) >= need:
            continue
    if current:
        raise invalid(f"truncated {n_ports}-port data in {path.name}", "BAD_SPARAMS")
    if not records:
        raise invalid(f"no S-parameter data in {path.name}", "BAD_SPARAMS")
    freq = np.empty(len(records), dtype=float)
    s = np.zeros((n_ports, n_ports, len(records)), dtype=complex)
    for k, rec in enumerate(records):
        freq[k] = rec[0] * unit / 1e9
        pairs = np.asarray(rec[1:]).reshape(n_ports, n_ports, 2)
        for i in range(n_ports):
            for j in range(n_ports):
                a, b = pairs[i, j]
                if fmt == "RI":
                    s[i, j, k] = complex(a, b)
                elif fmt == "MA":
                    s[i, j, k] = a * np.exp(1j * np.deg2rad(b))
                else:
                    s[i, j, k] = 10 ** (a / 20) * np.exp(1j * np.deg2rad(b))
    order = np.argsort(freq)
    return freq[order], s[:, :, order]


def write_touchstone_n(path: Path, freq_ghz: FloatArr, s: ComplexArr, z0: float = 50.0) -> None:
    """Write a full N-port S matrix in RI format, one frequency per line."""
    n = s.shape[0]
    if s.shape[1] != n or s.shape[2] != len(freq_ghz):
        raise invalid("S matrix shape must be (N, N, frequency)", "BAD_SPARAMS")
    lines = [f"! antenna-cli {n}-port S-parameters", f"# GHZ S RI R {z0:g}"]
    for k, f in enumerate(freq_ghz):
        values = [f"{f:.9g}"]
        for i in range(n):
            for j in range(n):
                z = s[i, j, k]
                values += [f"{z.real:.9g}", f"{z.imag:.9g}"]
        lines.append(" ".join(values))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def nport_metrics(
    freq_ghz: FloatArr, s: ComplexArr, band_ghz: tuple[float, float]
) -> dict[str, Any]:
    """Per-port return loss and worst-case isolation over a band."""
    lo, hi = min(band_ghz), max(band_ghz)
    mask = (freq_ghz >= lo) & (freq_ghz <= hi)
    if not mask.any():
        raise invalid("band is outside the swept frequencies", "BAND_NOT_IN_SWEEP", band=band_ghz)
    n = s.shape[0]
    db = 20 * np.log10(np.maximum(np.abs(s), 1e-12))
    out: dict[str, Any] = {"ports": [], "isolation_db": None}
    for i in range(n):
        out["ports"].append(
            {
                "port": i + 1,
                "return_loss_db": round(float(db[i, i, mask].min()), 3),
                "worst_return_loss_db": round(float(db[i, i, mask].max()), 3),
            }
        )
    if n > 1:
        worst = -np.inf
        for i in range(n):
            for j in range(n):
                if i != j:
                    worst = max(worst, float(db[i, j, mask].max()))
        out["isolation_db"] = round(worst, 3)
        if n == 2:
            s11 = s[0, 0, mask]
            s12 = s[0, 1, mask]
            s21 = s[1, 0, mask]
            s22 = s[1, 1, mask]
            num = np.abs(np.conj(s11) * s12 + np.conj(s21) * s22) ** 2
            den = (1.0 - np.abs(s11) ** 2 - np.abs(s21) ** 2) * (
                1.0 - np.abs(s22) ** 2 - np.abs(s12) ** 2
            )
            valid = den > 1e-12
            if valid.any():
                ecc = np.clip(num[valid] / den[valid], 0.0, 1.0)
                ecc_max = float(np.max(ecc))
                out["ecc_sparam_max"] = round(ecc_max, 5)
                out["diversity_gain_db_min"] = round(float(10.0 * np.sqrt(1.0 - ecc_max**2)), 3)
            tarc = np.sqrt((np.abs(s11 + s12) ** 2 + np.abs(s21 + s22) ** 2) / 2.0)
            tarc_db = 20.0 * np.log10(np.maximum(tarc, 1e-12))
            out["tarc_db_max"] = round(float(np.max(tarc_db)), 3)
    return out
