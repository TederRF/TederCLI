"""Golden parity with the validated legacy octopus designs (fixtures exported by scripts/export_golden.py)."""

import json
from itertools import combinations
from pathlib import Path

import pytest
from shapely.geometry import shape

from antenna_cli.drc import check_design
from antenna_cli.geometry import to_models
from antenna_cli.mesh import ANCHOR, estimate_mesh
from antenna_cli.schemas import Design, Port, Spec, Substrate
from antenna_cli.synth import equations as eq

HERE = Path(__file__).parent
CASES = ["compact40_edgeport_final", "candidate_opt_2p45"]


def load(case: str) -> dict:
    return json.loads((HERE / f"{case}.json").read_text())


def as_design(data: dict) -> Design:
    s = data["substrate"]
    w, h = data["board_mm"]
    return Design(
        name=data["case"],
        family="image-radiator",
        substrate=Substrate(id="fr4", name="FR-4", er=s["er"], tand=s["tand"], h_mm=s["h_mm"]),
        board_mm=(w, h),
        layers={"top": to_models(shape(data["top"])), "bottom": to_models(shape(data["bottom"]))},
        port=Port(x_mm=w / 2, y_mm=0.0, width_mm=data["feed_width_mm"]),
        spec=Spec(freq_ghz=2.45, size_mm=(w, h)),
        params={},
    )


@pytest.mark.parametrize("case", CASES)
def test_validated_design_passes_new_drc(case):
    result = check_design(as_design(load(case)))
    assert result["ok"], result["violations"]


@pytest.mark.parametrize("case", CASES)
def test_arm_gap_matches_legacy_metric(case):
    data = load(case)
    arms = [shape(a) for a in data["arms"]]
    gap = min(a.distance(b) for a, b in combinations(arms, 2))
    legacy = data["legacy_metrics"]["minimum_exposed_arm_gap_mm"]
    assert gap == pytest.approx(legacy, abs=0.02)
    assert gap > data["legacy_rules"]["min_exposed_arm_gap_mm"]


@pytest.mark.parametrize("case", CASES)
def test_feed_width_is_the_hammerstad_50_ohm_line(case):
    data = load(case)
    s = data["substrate"]
    assert eq.microstrip_width_for_z0(50.0, s["er"], s["h_mm"]) == pytest.approx(
        data["feed_width_mm"], rel=0.02
    )


def test_mesh_estimator_is_anchored_on_the_finished_run():
    data = load("compact40_edgeport_final")
    assert tuple(data["board_mm"]) == ANCHOR["board_mm"]
    est = estimate_mesh(as_design(data))
    assert est.within_budget
    assert est.volume_elements == pytest.approx(ANCHOR["tets"], rel=0.3)
