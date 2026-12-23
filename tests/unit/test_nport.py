"""N-port Touchstone parser and metrics, exercised on a known 2-port file."""

import numpy as np
import pytest

from antenna_cli.analysis.nport import nport_metrics, read_touchstone_n, write_touchstone_n
from antenna_cli.errors import AntennaError


def _touchstone(path):
    # -10 dB return loss on port 1, -20 dB isolation both ways, port 2 matched.
    path.write_text(
        "! test 2-port\n# GHz S RI R 50\n"
        "2.0 0.3 0.0  0.1 0.0  0.1 0.0  0.2 0.0\n"
        "2.1 0.2 0.0  0.1 0.0  0.1 0.0  0.2 0.0\n"
        "2.2 0.1 0.0  0.1 0.0  0.1 0.0  0.2 0.0\n"
    )
    return path


def test_read_two_port_and_isolation(tmp_path):
    p = tmp_path / "x.s2p"
    _touchstone(p)
    f, s = read_touchstone_n(p, 2)
    assert f.tolist() == [2.0, 2.1, 2.2]
    assert s[0, 0, 1] == pytest.approx(0.2) and s[1, 0, 2] == pytest.approx(0.1)
    m = nport_metrics(f, s, (2.0, 2.15))
    assert m["isolation_db"] == pytest.approx(-20.0)
    assert m["ports"][0]["return_loss_db"] == pytest.approx(-14.0, abs=0.1)
    assert m["ports"][0]["worst_return_loss_db"] == pytest.approx(-10.5, abs=0.1)
    assert m["ports"][1]["return_loss_db"] == pytest.approx(-14.0, abs=0.1)
    assert 0.0 <= m["ecc_sparam_max"] <= 1.0
    assert 0.0 <= m["diversity_gain_db_min"] <= 10.0
    assert m["tarc_db_max"] < 0.0


def test_round_trip_full_matrix(tmp_path):
    f = np.linspace(1.0, 2.0, 4)
    s = np.zeros((2, 2, 4), complex)
    s[0, 0] = 0.1
    s[1, 1] = 0.2
    s[0, 1] = s[1, 0] = 10 ** (-15 / 20)
    p = tmp_path / "rt.s2p"
    write_touchstone_n(p, f, s)
    f2, s2 = read_touchstone_n(p, 2)
    assert np.allclose(f2, f) and np.allclose(s2, s)


def test_truncated_and_bad_band_are_errors(tmp_path):
    p = tmp_path / "bad.s2p"
    p.write_text("# GHz S RI R 50\n2.0 0.1 0.0 0.1 0.0\n")
    with pytest.raises(AntennaError):
        read_touchstone_n(p, 2)
    f, s = read_touchstone_n(_touchstone(tmp_path / "x.s2p"), 2)
    with pytest.raises(AntennaError):
        nport_metrics(f, s, (5, 6))
