"""Solver-free physics: Q from input impedance and far-field pattern summaries."""

import numpy as np
import pytest

from antenna_cli.analysis.antenna_q import antenna_q, q_bandwidth_mhz, q_fractional_bandwidth
from antenna_cli.analysis.pattern import hpbw_deg, pattern_summary
from antenna_cli.errors import AntennaError


def test_q_of_a_series_rlc_matches_the_analytic_value():
    r_ohm, l_h, c_f = 10.0, 20e-9, 1e-12
    f0 = 1 / (2 * np.pi * np.sqrt(l_h * c_f))
    f = np.linspace(f0 * 0.5, f0 * 1.5, 401)
    w = 2 * np.pi * f
    z = r_ohm + 1j * (w * l_h - 1 / (w * c_f))
    s11 = (z - 50) / (z + 50)
    q = antenna_q(f, s11, f0)
    expected = np.sqrt(l_h / c_f) / r_ohm
    assert q == pytest.approx(expected, rel=0.02)
    # Q-derived bandwidth is a sanity range, not the exact -10 dB width of an RLC.
    assert 0 < q_fractional_bandwidth(q) < 0.5
    assert q_bandwidth_mhz(q, f0) == pytest.approx(f0 * 1000 * q_fractional_bandwidth(q))


def test_q_rejects_bad_inputs():
    f = np.linspace(1, 2, 10)
    with pytest.raises(AntennaError):
        antenna_q(f[:3], np.ones(3, complex) * 0.5, 1.5)
    with pytest.raises(AntennaError):
        antenna_q(f, np.ones(10, complex), 1.5)  # |S11| = 1 -> singular Z


def test_hpbw_of_a_cosine_beam():
    angles = np.arange(0, 361, 1.0)
    cut = 10 * np.log10(np.maximum(np.cos(np.deg2rad(angles)) ** 4, 1e-9))
    width = hpbw_deg(angles, cut)
    assert width == pytest.approx(65.5, abs=1.1)  # cos^4 power: half power at +/-32.8 deg


def test_pattern_summary_orders_quantities():
    theta = np.arange(0, 181, 5.0)
    phi = np.arange(0, 360, 5.0)
    t, p = np.meshgrid(np.deg2rad(theta), np.deg2rad(phi))
    d = np.maximum(np.cos(t), 0) ** 2 + 1e-6
    g = d * 0.5  # 50 % radiation efficiency
    r = g * 0.8  # 20 % mismatch loss
    s = pattern_summary(theta, phi, d, g, r)
    assert s["directivity_dbi"] == pytest.approx(0.0, abs=0.2)
    assert s["radiation_efficiency"] == pytest.approx(0.5, abs=0.02)
    assert s["total_efficiency"] == pytest.approx(0.4, abs=0.02)
    assert s["realized_gain_dbi"] < s["gain_dbi"] < s["directivity_dbi"]
    assert s["hpbw_e_deg"] > 0 and s["front_to_back_db"] > 10


def test_compute_metrics_adds_q_and_farfield_fields():
    from antenna_cli.analysis.metrics import compute_metrics
    from antenna_cli.schemas import Spec

    f = np.linspace(2.0, 3.0, 281)
    g = 0.4 * np.exp(1j * 3 * f)
    m = compute_metrics(
        f,
        g,
        Spec(freq_ghz=2.45),
        engine="hfss",
        directivity_dbi=7.0,
        realized_gain_dbi=2.0,
        total_efficiency=0.2,
        front_to_back_db=15.0,
        hpbw_e_deg=70.0,
        hpbw_h_deg=80.0,
    )
    assert m.q_factor and m.q_factor > 0 and m.q_bandwidth_mhz
    assert (m.directivity_dbi, m.realized_gain_dbi, m.hpbw_e_deg) == (7.0, 2.0, 70.0)
