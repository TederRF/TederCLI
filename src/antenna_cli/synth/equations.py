"""Closed-form antenna and transmission-line equations.

All lengths in millimetres, frequencies in GHz, unless a name says otherwise.
Sources: Balanis, *Antenna Theory: Analysis and Design* (microstrip patch chapter);
Hammerstad and Jensen microstrip synthesis as given in Pozar, *Microwave Engineering*.
"""

from __future__ import annotations

import math

C_MM_GHZ = 299.792458  # speed of light in mm * GHz (c / 1e9 in mm/s)


def wavelength_mm(freq_ghz: float) -> float:
    return C_MM_GHZ / freq_ghz


def microstrip_eeff(er: float, w_mm: float, h_mm: float) -> float:
    """Static effective permittivity of a microstrip line (Hammerstad)."""
    u = w_mm / h_mm
    return float((er + 1) / 2 + (er - 1) / 2 / math.sqrt(1 + 12 / u))


def microstrip_width_for_z0(z0: float, er: float, h_mm: float) -> float:
    """Microstrip width giving characteristic impedance z0 (Pozar, eq. 3.197)."""
    a = z0 / 60 * math.sqrt((er + 1) / 2) + (er - 1) / (er + 1) * (0.23 + 0.11 / er)
    wh = 8 * math.exp(a) / (math.exp(2 * a) - 2)
    if wh > 2:
        b = 377 * math.pi / (2 * z0 * math.sqrt(er))
        wh = (
            2
            / math.pi
            * (
                b
                - 1
                - math.log(2 * b - 1)
                + (er - 1) / (2 * er) * (math.log(b - 1) + 0.39 - 0.61 / er)
            )
        )
    return float(wh * h_mm)


def microstrip_z0(er: float, w_mm: float, h_mm: float) -> float:
    """Characteristic impedance of a microstrip line (Hammerstad-Jensen static)."""
    u = w_mm / h_mm
    ee = microstrip_eeff(er, w_mm, h_mm)
    if u <= 1:
        return float(60 / math.sqrt(ee) * math.log(8 / u + u / 4))
    return float(120 * math.pi / (math.sqrt(ee) * (u + 1.393 + 0.667 * math.log(u + 1.444))))


def patch_width_mm(freq_ghz: float, er: float) -> float:
    """Rectangular patch width W = c / (2 f) * sqrt(2 / (er + 1))."""
    return float(C_MM_GHZ / (2 * freq_ghz) * math.sqrt(2 / (er + 1)))


def patch_eeff(er: float, w_mm: float, h_mm: float) -> float:
    return float((er + 1) / 2 + (er - 1) / 2 / math.sqrt(1 + 12 * h_mm / w_mm))


def patch_delta_l_mm(eeff: float, w_mm: float, h_mm: float) -> float:
    """Fringing extension of each radiating edge."""
    return float(
        0.412 * h_mm * (eeff + 0.3) * (w_mm / h_mm + 0.264) / ((eeff - 0.258) * (w_mm / h_mm + 0.8))
    )


def patch_length_mm(freq_ghz: float, er: float, w_mm: float, h_mm: float) -> float:
    eeff = patch_eeff(er, w_mm, h_mm)
    dl = patch_delta_l_mm(eeff, w_mm, h_mm)
    return float(C_MM_GHZ / (2 * freq_ghz * math.sqrt(eeff)) - 2 * dl)


def patch_resonant_freq_ghz(length_mm: float, er: float, w_mm: float, h_mm: float) -> float:
    """Inverse of `patch_length_mm`: resonant frequency of a rectangular patch."""
    eeff = patch_eeff(er, w_mm, h_mm)
    dl = patch_delta_l_mm(eeff, w_mm, h_mm)
    return float(C_MM_GHZ / (2 * (length_mm + 2 * dl) * math.sqrt(eeff)))


def patch_edge_resistance(freq_ghz: float, er: float, w_mm: float, h_mm: float) -> float:
    """Approximate edge input resistance of a rectangular patch (Balanis, cavity model)."""
    lam0 = wavelength_mm(freq_ghz)
    ratio = w_mm / lam0
    # Radiation conductance of one slot, ignoring mutual conductance (Balanis, cavity model).
    g1 = ratio**2 / 90 if ratio < 1 else ratio / 120
    return float(1 / (2 * g1))


def inset_depth_mm(length_mm: float, r_edge: float, r_in: float = 50.0) -> float:
    """Inset depth y0 from Rin = Redge * cos^2(pi*y0/L)."""
    if r_edge <= r_in:
        return 0.0
    ratio = math.sqrt(r_in / r_edge)
    return float(length_mm / math.pi * math.acos(ratio))


def slot_length_mm(freq_ghz: float, er: float) -> float:
    """Half-wave slot length in a ground plane on a substrate, eeff ~ (er+1)/2."""
    eeff = (er + 1) / 2
    return float(0.5 * wavelength_mm(freq_ghz) / math.sqrt(eeff))


def shorted_patch_length_mm(freq_ghz: float, er: float, w_mm: float, h_mm: float) -> float:
    """Quarter-wave shorted patch length: one open edge (fringing dL), one shorted edge.

    A patch grounded along one full edge is a quarter-wave cavity instead of the usual
    half-wave cavity, so it resonates at the same frequency with about half the physical
    length: L = c / (4 f sqrt(eeff)) - dL, with only the open edge's fringing extension
    subtracted (Balanis, *Antenna Theory*, 4th ed., ch. 14, shorted-patch / PIFA limit).
    """
    eeff = patch_eeff(er, w_mm, h_mm)
    dl = patch_delta_l_mm(eeff, w_mm, h_mm)
    return float(C_MM_GHZ / (4 * freq_ghz * math.sqrt(eeff)) - dl)


def shorted_patch_resonant_freq_ghz(length_mm: float, er: float, w_mm: float, h_mm: float) -> float:
    """Inverse of `shorted_patch_length_mm`."""
    eeff = patch_eeff(er, w_mm, h_mm)
    dl = patch_delta_l_mm(eeff, w_mm, h_mm)
    return float(C_MM_GHZ / (4 * (length_mm + dl) * math.sqrt(eeff)))


def shorted_patch_inset_depth_mm(length_mm: float, r_edge: float, r_in: float = 50.0) -> float:
    """Feed-tap inset depth from the open edge of a shorted (quarter-wave) patch.

    The cavity is open at y=0 (the fed edge, voltage antinode, R = r_edge) and shorted at
    y=L (voltage node, R = 0), so R(y) = r_edge * cos^2(pi*y / (2L)): half the angular rate
    of the open-open half-wave patch's R(y) = r_edge * cos^2(pi*y/L) used by
    `inset_depth_mm`. Using the half-wave formula here (an earlier version of this function
    did) under-estimates the required inset by about 2x and the real feed point is then
    never reached even at the tuning loop's `match` ceiling: confirmed against a real HFSS
    Student solve, which stalled at S11 ~ -4.4 dB regardless of `match` (Balanis, *Antenna
    Theory*, 4th ed., ch. 14, shorted-patch / PIFA limit).
    """
    if r_edge <= r_in:
        return 0.0
    ratio = math.sqrt(r_in / r_edge)
    return float(2 * length_mm / math.pi * math.acos(ratio))


def check_substrate_thickness(h_mm: float, freq_ghz: float, er: float) -> list[str]:
    """Return warnings when h/lambda is outside the usual microstrip antenna range."""
    lam_d = wavelength_mm(freq_ghz) / math.sqrt(er)
    ratio = h_mm / lam_d
    out: list[str] = []
    if ratio > 0.1:
        out.append(f"h/lambda_d = {ratio:.3f} is above 0.1; surface waves dominate")
    elif ratio < 0.001:
        out.append(f"h/lambda_d = {ratio:.4f} is below 0.001; bandwidth will be very small")
    return out


# --- Wideband, multiband and compact printed antennas -------------------------------------------
# These are first-order starting points from the cited literature. Every one of them is refined
# by the HFSS tuning loop; none is a substitute for a full-wave solve.


def printed_eeff(er: float) -> float:
    """Effective permittivity of a printed radiator with air on one side, ~ (er + 1) / 2."""
    return (er + 1) / 2
