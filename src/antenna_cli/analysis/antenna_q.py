"""Antenna Q and Q-derived fractional bandwidth from a measured or simulated S11.

Yaghjian and Best, "Impedance, bandwidth, and Q of antennas", IEEE Trans. Antennas
Propag. 53(4), 2005: for input impedance Z(w) = R + jX, evaluate the impedance derivative
at the resonance w0 (X = 0):

    Q(w0) = w0 / (2 R(w0)) * sqrt(R'(w0)^2 + (X'(w0) + |X(w0)| / w0)^2)

For a matched antenna the fractional bandwidth at VSWR <= S is approximately
(S - 1) / (Q sqrt(S)).
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from ..errors import invalid

FloatArr = NDArray[np.float64]
ComplexArr = NDArray[np.complex128]
#: -10 dB return loss as a voltage standing-wave ratio.
VSWR_AT_MINUS_10_DB = (1 + 10 ** (-10 / 20)) / (1 - 10 ** (-10 / 20))


def _impedance(s11: ComplexArr, z0: float) -> ComplexArr:
    g = np.asarray(s11, dtype=complex)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = z0 * (1 + g) / (1 - g)
    if not np.all(np.isfinite(z)):
        raise invalid("S11 reaches the unit circle: input impedance is singular", "BAD_SPARAMS")
    return np.asarray(z, dtype=complex)


def antenna_q(freq_ghz: FloatArr, s11: ComplexArr, f0_ghz: float, z0: float = 50.0) -> float:
    """Q at `f0_ghz` from the impedance derivative (Yaghjian-Best)."""
    f = np.asarray(freq_ghz, dtype=float)
    s = np.asarray(s11)
    if f.ndim != 1 or f.size != s.size or f.size < 5:
        raise invalid("Q needs at least 5 matching frequency points", "BAD_SPARAMS")
    order = np.argsort(f)
    f, s = f[order], s[order]
    w = 2 * np.pi * f
    z = _impedance(s, z0)
    dr = np.gradient(z.real, w)
    dx = np.gradient(z.imag, w)
    w0 = 2 * np.pi * f0_ghz
    r0 = float(np.interp(w0, w, z.real))
    x0 = float(np.interp(w0, w, z.imag))
    if r0 <= 0:
        raise invalid("input resistance is not positive at f0", "BAD_SPARAMS")
    r_prime = float(np.interp(w0, w, dr))
    x_prime = float(np.interp(w0, w, dx))
    q = w0 / (2 * r0) * float(np.hypot(r_prime, x_prime + abs(x0) / w0))
    if not np.isfinite(q) or q <= 0:
        raise invalid("Q is not finite", "BAD_SPARAMS")
    return q


def q_fractional_bandwidth(q: float, vswr: float = VSWR_AT_MINUS_10_DB) -> float:
    """Fractional bandwidth of a matched antenna at the VSWR limit."""
    if q <= 0 or vswr <= 1:
        raise invalid("Q must be positive and VSWR above 1", "BAD_Q")
    return (vswr - 1) / (q * float(np.sqrt(vswr)))


def q_bandwidth_mhz(q: float, f0_ghz: float, vswr: float = VSWR_AT_MINUS_10_DB) -> float:
    return f0_ghz * 1000.0 * q_fractional_bandwidth(q, vswr)
