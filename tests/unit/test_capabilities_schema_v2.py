"""F1 capability cache/refusal and F2 schema v2 (ports, lumped elements, boundary)."""

import json

import pytest

from antenna_cli import kb
from antenna_cli.drc import check_design
from antenna_cli.engine import capabilities as caps
from antenna_cli.errors import AntennaError
from antenna_cli.families import get_family
from antenna_cli.profile import ANS_YS
from antenna_cli.schemas import BoundaryRecipe, LumpedElement, PolygonModel, Port, Spec

FR4 = kb.get_substrate("fr4").to_substrate()


def test_capability_cache_round_trip_and_require(tmp_path):
    report = {
        "features": [
            {"feature": "febi", "state": "available", "detail": ""},
            {"feature": "sbr_plus", "state": "not_available", "detail": "licence"},
        ]
    }
    caps.store_cache(tmp_path, ANS_YS, report)
    assert caps.status(tmp_path, ANS_YS, "febi") == "available"
    assert caps.status(tmp_path, ANS_YS, "sbr_plus") == "not_available"
    assert caps.require(tmp_path, ANS_YS, "febi", run_probe=lambda: None) == "available"
    with pytest.raises(AntennaError) as e:
        caps.require(tmp_path, ANS_YS, "sbr_plus", run_probe=lambda: None)
    assert e.value.subcode == "FEATURE_NOT_LICENSED"
    assert json.loads((tmp_path / caps.CACHE_FILE).read_text())[caps.cache_key(ANS_YS)]


def test_require_probes_once_when_cache_is_empty(tmp_path):
    calls = []

    def probe():
        calls.append(1)
        return caps.store_cache(
            tmp_path,
            ANS_YS,
            {"features": [{"feature": "pml", "state": "available", "detail": ""}]},
        )

    assert caps.require(tmp_path, ANS_YS, "pml", run_probe=probe) == "available"
    assert len(calls) == 1


def _design():
    return get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)


def test_v1_design_loads_with_v2_defaults():
    d = _design()
    assert d.ports == [] and d.lumped == [] and d.boundary.type == "radiation"
    assert d.all_ports() == [d.port]
    assert d.port.kind == "lumped" and d.port.impedance_ohm == 50


def test_v2_ports_lumped_and_boundary_round_trip():
    d = _design()
    extra = Port(x_mm=10, y_mm=0, width_mm=2, kind="wave", name="P2", height_mm=6)
    el = LumpedElement(
        name="sw",
        polygon=PolygonModel(exterior=[(0, 0), (1, 0), (1, 1), (0, 1)]),
        states={"on": {"r_ohm": 1}, "off": {"c_pf": 0.1}},
    )
    d2 = d.model_copy(
        update={
            "ports": [d.port, extra],
            "lumped": [el],
            "boundary": BoundaryRecipe(type="febi", symmetry="perfect_h", lattice=True),
        }
    )
    again = type(d).model_validate_json(d2.model_dump_json())
    assert [p.name for p in again.all_ports()] == ["P1", "P2"]
    assert again.lumped[0].states["off"] == {"c_pf": 0.1}
    assert again.boundary.symmetry == "perfect_h"
    assert check_design(again)["ok"]


def test_drc_flags_bad_v2_features():
    d = _design()
    bad_port = Port(x_mm=-1, y_mm=0, width_mm=2, kind="floquet", name="F")
    bad_lumped = LumpedElement(name="bad", polygon=PolygonModel(exterior=[(0, 0), (1, 0), (1, 1)]))
    d2 = d.model_copy(update={"ports": [d.port, bad_port], "lumped": [bad_lumped]})
    result = check_design(d2)
    assert not result["ok"]
    assert any("outside the board" in v for v in result["violations"])
    assert any("Floquet port needs a lattice" in v for v in result["violations"])
    assert any("no R, L or C" in v for v in result["violations"])


def test_symmetry_violation_when_copper_is_asymmetric():
    d = _design()
    d2 = d.model_copy(
        update={
            "boundary": BoundaryRecipe(symmetry="perfect_e"),
            "layers": {
                **d.layers,
                "top": [
                    PolygonModel(exterior=[(0, 0), (10, 0), (10, 10), (0, 10)]),
                    *d.layers["top"][1:],
                ],
            },
        }
    )
    result = check_design(d2)
    assert any("not symmetric" in v for v in result["violations"])


def test_switch_states_apply_to_lumped_elements():
    from antenna_cli.design import apply_state
    from antenna_cli.families import get_family

    d = get_family("slot-switched").build(Spec(freq_ghz=2.45), FR4)
    assert d.lumped[0].r_ohm == 1.0 and d.params["state"] == "on"
    off = apply_state(d, "off")
    assert off.lumped[0].c_pf == 0.1 and off.lumped[0].r_ohm == 0.0
    assert off.params["state"] == "off" and off.lumped[0].states["on"]["r_ohm"] == 1.0
    with pytest.raises(AntennaError) as e:
        apply_state(d, "maybe")
    assert e.value.subcode == "UNKNOWN_STATE"


def test_mimo_family_has_two_ports_and_drivable_drc():
    from antenna_cli.families import get_family

    d = get_family("mimo-patch-2").build(Spec(freq_ghz=2.45), FR4)
    assert [p.name for p in d.all_ports()] == ["P1", "P2"]
    assert d.ports[1].x_mm > d.ports[0].x_mm
    assert check_design(d)["ok"]
