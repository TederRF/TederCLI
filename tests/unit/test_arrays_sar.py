"""C6 finite-array geometry and C8 phantom schema (solver-free)."""

import pytest

from antenna_cli import kb
from antenna_cli.arrays import build_array, parse_grid, scan_phases
from antenna_cli.drc import check_design
from antenna_cli.families import get_family
from antenna_cli.schemas import Phantom, Spec

FR4 = kb.get_substrate("fr4").to_substrate()


@pytest.fixture
def element():
    return get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)


def test_grid_parser():
    assert parse_grid("2x4") == (2, 4)
    with pytest.raises(Exception):
        parse_grid("0x4")
    with pytest.raises(Exception):
        parse_grid("bad")


def test_array_has_one_port_per_element(element):
    a = build_array(element, nx=1, ny=4, spacing_mm=(61.2, 61.2))
    assert len(a.all_ports()) == 4
    assert a.ports[-1].y_mm > a.ports[0].y_mm
    assert a.params["array"]["ny"] == 4
    assert check_design(a)["ok"]


def test_scan_phases_progress_for_four_elements():
    phases = scan_phases(61.2, 2.45, 20.0, 4)
    assert len(phases) == 4 and phases[0] == 0 and phases[1] < 0
    assert phases[2] == pytest.approx(2 * phases[1])


def test_phantom_schema():
    p = Phantom(tissue="fat", distance_mm=2, thickness_mm=10, input_power_w=0.5)
    assert p.model_dump()["tissue"] == "fat"
