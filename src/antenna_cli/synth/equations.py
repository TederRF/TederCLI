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


def quarter_wave_transformer_z(z_load: float, z_source: float = 50.0) -> float:
    """Impedance of a quarter-wave section matching z_load to z_source."""
    return float(math.sqrt(z_load * z_source))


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


def circular_patch_radius_mm(freq_ghz: float, er: float, h_mm: float) -> float:
    """Circular patch radius with fringing correction (Balanis eq. 14-67/14-68)."""
    f_hz = freq_ghz * 1e9
    f_cm = 8.791e9 / (f_hz * math.sqrt(er))  # in cm
    h_cm = h_mm / 10
    a_cm = f_cm / math.sqrt(
        1 + 2 * h_cm / (math.pi * er * f_cm) * (math.log(math.pi * f_cm / (2 * h_cm)) + 1.7726)
    )
    return float(a_cm * 10)


def monopole_length_mm(freq_ghz: float, er: float, k: float = 0.24) -> float:
    """Printed monopole length ~ k * lambda0 / sqrt(eeff) with eeff ~ (er+1)/2.

    k = 0.25 is the ideal quarter wave; 0.24 allows for end effect. This is a starting
    point only: real resonance depends on ground size, shape and connector.
    """
    eeff = (er + 1) / 2
    return float(k * wavelength_mm(freq_ghz) / math.sqrt(eeff))


def dipole_arm_length_mm(freq_ghz: float, er: float, k: float = 0.24) -> float:
    return monopole_length_mm(freq_ghz, er, k)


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


def triangular_patch_side_mm(freq_ghz: float, er: float) -> float:
    """Equilateral triangular patch side for the dominant TM10 mode: f10 = 2c / (3 a sqrt(er)).

    This ignores the fringing correction used for rectangular patches, so the side is a
    first-order estimate only; triangular patches sized this way commonly resonate a few
    percent low and are undersized slightly by the HFSS tuning loop (Garg, Bhartia, Bahl,
    Ittipiboon, *Microstrip Antenna Design Handbook*, ch. 3; Dahele and Lee, "On the
    resonant frequencies of the triangular patch antenna", IEEE TAP 35(1), 1987).
    """
    return float(2 * C_MM_GHZ / (3 * freq_ghz * math.sqrt(er)))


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


def disc_monopole_radius_mm(f_low_ghz: float, er: float, gap_mm: float = 1.0) -> float:
    """Disc radius whose lower -10 dB edge is f_low.

    Agrawal, Kumar and Ray, "Wide-band planar monopole antennas", IEEE Trans. Antennas
    Propag., 46(2), 1998: f_L = 7.2 / ((l + r + p) k) GHz with lengths in cm, where
    l = 2a (height), r = a/4 (equal-area cylinder radius), p = feed gap. For a printed
    disc on FR-4 the empirical factor is k ~ 1.15 (Ray, "Design aspects of printed monopole
    antennas for ultra-wide band applications", Int. J. Antennas Propag., 2008); here it is
    scaled to other substrates by sqrt(eeff / eeff_FR4). Solving: a = (7.2 / (f_L k) - p) / 2.25.
    """
    a_cm = (7.2 / (f_low_ghz * _disc_k(er)) - gap_mm / 10) / 2.25
    return float(a_cm * 10)


def _disc_k(er: float) -> float:
    return 1.15 * math.sqrt(printed_eeff(er) / printed_eeff(4.4))


def disc_monopole_f_low_ghz(radius_mm: float, er: float, gap_mm: float = 1.0) -> float:
    return float(7.2 / ((2.25 * radius_mm / 10 + gap_mm / 10) * _disc_k(er)))


def sierpinski_height_mm(freq_ghz: float, er: float, band: int = 1) -> float:
    """Gasket height whose band `band` sits at freq.

    Puente et al., "Fractal multiband antenna based on the Sierpinski gasket", Electron.
    Lett. 32(1), 1996, and IEEE TAP 46(4), 1998: f_n ~ 0.26 (c / h) * 2**n. Checked against
    the published 88.9 mm monopole (1.74, 3.51, 6.95, 13.89 GHz for n = 1..4). The printed
    version is scaled by 1 / sqrt(eeff).
    """
    return float(0.26 * C_MM_GHZ * 2**band / freq_ghz / math.sqrt(printed_eeff(er)))


def ifa_total_length_mm(freq_ghz: float, er: float) -> float:
    """Printed inverted-F: radiating arm L plus height H ~ c / (4 f sqrt(eeff))."""
    return float(C_MM_GHZ / (4 * freq_ghz * math.sqrt(printed_eeff(er))))


def vivaldi_aperture_mm(f_low_ghz: float, er: float) -> float:
    """Antipodal Vivaldi aperture width ~ half a wavelength at the lowest frequency."""
    return float(C_MM_GHZ / (2 * f_low_ghz * math.sqrt(printed_eeff(er))))


def patch_q_estimate(freq_ghz: float, er: float, h_mm: float) -> float:
    """Thin-substrate radiation Q of a patch, Q ~ c sqrt(er) / (4 f h) (Balanis, ch. 14)."""
    return float(C_MM_GHZ * math.sqrt(er) / (4 * freq_ghz * h_mm))


def truncated_corner_mm(side_mm: float, q: float) -> float:
    """Leg length c of each truncated corner for single-feed CP.

    The two cut corners remove dS = c**2 from S = side**2; CP needs dS / S = 1 / (2 Q)
    (Garg, Bhartia, Bahl, Ittipiboon, Microstrip Antenna Design Handbook, ch. 8).
    """
    return float(side_mm * math.sqrt(1 / (2 * q)))
