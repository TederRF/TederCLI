"""Tolerance/yield helpers that need no solve: sampling, manufacturing perturbation, inputs.
The study itself runs against real HFSS in tests/integration/test_hfss_pipeline.py."""

import numpy as np
import pytest

from antenna_cli import kb, service
from antenna_cli import robustness as rb
from antenna_cli.errors import AntennaError
from antenna_cli.families import get_family
from antenna_cli.geometry import from_models
from antenna_cli.schemas import Spec
from antenna_cli.store import Store
from antenna_cli.validation import tolerance_check


@pytest.fixture
def design():
    sub = kb.get_substrate("fr4").to_substrate()
    return get_family("patch-rect").build(Spec(freq_ghz=2.45, size_mm=(50, 50)), sub)


def test_latin_hypercube_has_one_point_per_stratum():
    pts = rb.latin_hypercube(10, 4, seed=3)
    assert pts.shape == (10, 4) and pts.min() >= -1 and pts.max() <= 1
    for d in range(4):
        strata = np.floor((pts[:, d] + 1) / 2 * 10).astype(int)
        assert sorted(strata) == list(range(10))


def test_perturb_keeps_geometry_and_port_contact(design):
    v = rb.perturb(design, np.array([1.0, -1.0, 0.0, -1.0]), rb.Tolerances(), 0)
    assert v.substrate.er == pytest.approx(design.substrate.er * 1.03)
    assert v.substrate.h_mm == pytest.approx(design.substrate.h_mm * 0.95)
    assert v.params == design.params  # nominal geometry: not re-synthesised
    top0, top1 = from_models(design.layers["top"]), from_models(v.layers["top"])
    assert top1.area < top0.area  # under-etched copper
    assert top1.bounds[1] == pytest.approx(0.0)  # trace still reaches the port edge y = 0
    assert rb.perturb(design, np.zeros(4), rb.Tolerances(), 1).layers == design.layers


def test_bad_tolerances_are_refused():
    with pytest.raises(AntennaError):
        rb.Tolerances(er_pct=-1)
    with pytest.raises(AntennaError):
        rb.latin_hypercube(0, 4)


def test_target_must_be_design_or_run(tmp_path):
    with pytest.raises(AntennaError) as e:
        service.yield_study(Store(tmp_path / "home"))
    assert e.value.subcode == "BAD_TARGET"


def test_tolerance_check_statuses():
    assert tolerance_check(None).status == "not_run"
    hfss_ok = {"yield": 0.95, "min_yield": 0.9, "simulated": True, "samples_completed": 20}
    assert tolerance_check(hfss_ok).status == "pass"
    low = {**hfss_ok, "yield": 0.5}
    assert tolerance_check(low).status == "warn"
    assert tolerance_check({**hfss_ok, "yield": None}).status == "not_run"
