import json

import numpy as np
import pytest
from click.testing import CliRunner

from antenna_cli.analysis.matching import rank_matches
from antenna_cli.analysis.measurement import Trace, compare_traces, read_trace
from antenna_cli.cli import main
from antenna_cli.errors import AntennaError
from antenna_cli.robustness import worst_band_s11


def _trace(freq, reflection):
    return Trace(np.array(freq, dtype=float), np.array(reflection, dtype=complex), 50, "fixture")


def test_identical_linear_traces_with_partial_overlap():
    left = _trace([1, 2, 3, 4], [0.1, 0.2, 0.3, 0.4])
    right = _trace([1.5, 2.5, 3.5], [0.15, 0.25, 0.35])
    result = compare_traces(left, right, target=1.2, band=(1, 4))
    assert result["comparison_band_ghz"] == [1.5, 3.5]
    assert result["covers_requested_band"] is False
    assert result["rms_s11_error_db"] == pytest.approx(0)
    assert result["simulated_trace"]["s11_at_target_db"] is None
    assert result["evidence"] == "exploratory"


def test_disjoint_traces_fail():
    with pytest.raises(AntennaError) as error:
        compare_traces(_trace([1, 2], [0, 0]), _trace([3, 4], [0, 0]), target=2.45)
    assert error.value.subcode == "NO_OVERLAP"


def test_bandwidth_excludes_other_notches_and_requires_both_edges():
    trace = _trace([1, 2, 3, 4, 5, 6, 7], [0.8, 0.2, 0.8, 0.8, 0.1, 0.8, 0.8])
    result = compare_traces(trace, trace, target=2.45, band=(1, 7))
    # The deeper notch is at 5 GHz. The disconnected 2 GHz notch adds no bandwidth.
    assert result["f0_sim_ghz"] == 5
    assert 0 < result["simulated_trace"]["bandwidth_mhz"] < 2000
    cut = compare_traces(trace, trace, target=5, band=(1, 5))
    assert cut["f0_sim_ghz"] is None
    assert cut["simulated_trace"]["bandwidth_mhz"] is None


def test_match_improves_known_resistive_load():
    freq = [2.3, 2.4, 2.45, 2.5, 2.6]
    result = rank_matches(_trace(freq, [0.6] * len(freq)), (2.3, 2.6))
    candidate = result["candidates"][0]
    assert candidate["worst_s11_db"] < -10
    assert candidate["worst_dissipation_db"] > 0
    assert rank_matches(_trace(freq, [0] * len(freq)), (2.3, 2.6))["candidates"] == []


def test_full_band_yield_does_not_extrapolate():
    freq = np.array([2.3, 2.4, 2.5, 2.6])
    s11 = np.array([0.8, 0.2, 0.2, 0.8], dtype=complex)
    assert worst_band_s11(freq, s11, 2.4, 2.5) == pytest.approx(-13.9794)
    assert worst_band_s11(freq, s11, 2.2, 2.5) is None


def test_touchstone_normalizes_reference_impedance(tmp_path):
    pytest.importorskip("skrf")
    path = tmp_path / "75ohm.s1p"
    path.write_text("# MHz S RI R 75\n2400 0 0\n2450 0 0\n2500 0 0\n", encoding="utf-8")
    data = read_trace(path)
    assert data.original_ohm == 75
    np.testing.assert_allclose(data.reflection, 0.2)
    np.testing.assert_allclose(data.freq, [2.4, 2.45, 2.5])
    assert len(data.sha256) == 64


@pytest.mark.parametrize("data", ["2450 NaN 0\n2500 0 0", "2500 0 0\n2450 0 0", "invalid"])
def test_invalid_touchstone_rejected(tmp_path, data):
    pytest.importorskip("skrf")
    path = tmp_path / "invalid.s1p"
    path.write_text(f"# MHz S RI R 50\n{data}\n", encoding="utf-8")
    with pytest.raises(AntennaError) as error:
        read_trace(path)
    assert error.value.subcode == "BAD_SPARAMS"


def test_cli_saved_trace_report(tmp_path):
    pytest.importorskip("skrf")
    trace = tmp_path / "patch.s1p"
    trace.write_text(
        "# GHz S RI R 50\n2.3 .7 0\n2.4 .3 0\n2.45 .1 0\n2.5 .3 0\n2.6 .7 0\n",
        encoding="utf-8",
    )
    report = tmp_path / "report.json"
    args = [
        "compare",
        "--simulated",
        str(trace),
        "--target",
        "2.45",
        "--measured",
        str(trace),
        "--reference-plane",
        "SMA launch",
        "--out",
        str(report),
    ]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 0, result.output
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert saved["rms_s11_error_db"] == 0
    assert saved["declared_reference_plane"] == "SMA launch"
    assert saved["f0_sim_ghz"] == 2.45
    assert CliRunner().invoke(main, args).exit_code != 0
