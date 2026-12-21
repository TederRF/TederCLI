"""`antenna explain`: every KB type explains itself; generated types size a starting design."""

import json

import pytest
from click.testing import CliRunner

from antenna_cli import kb, service
from antenna_cli.cli import main
from antenna_cli.errors import AntennaError


@pytest.mark.parametrize("type_id", sorted(kb.types()))
def test_every_type_has_principle_sizing_and_evidence(type_id):
    out = service.explain(type_id)
    assert out["principle"] and out["sizing"] and out["evidence"]
    assert out["characteristics"]["bandwidth_typical"] != "not stated"
    assert out["characteristics"]["gain_typical"] != "not stated"


def test_generated_type_has_recipe_techniques_and_starting_design():
    out = service.explain("patch-rect", freq_ghz=2.45, substrate="fr4")
    assert out["generated"] and out["supported"]
    assert out["simulation_recipe"]["port"].startswith("50 ohm lumped port")
    assert any(t["id"] == "inset-feed" for t in out["techniques"])
    start = out["starting_design"]
    assert 25 < start["dimensions_mm"]["patch_l_mm"] < 32  # FR-4 2.45 GHz patch ~ 28-29 mm
    assert start["mesh_estimate"]["volume_elements"] > 0
    assert "golden" in out["evidence"]


@pytest.mark.parametrize(
    "type_id",
    sorted(
        t.id
        for t in kb.types().values()
        if t.family and not service.families()[t.family].needs_outline
    ),
)
def test_every_closed_form_type_sizes_a_starting_design(type_id):
    out = service.explain(type_id, freq_ghz=2.45)
    assert out["starting_design"]["feed"]["width_mm"] > 0


def test_unsupported_and_ungenerated_types_say_so():
    tri = service.explain("patch-triangular")
    assert tri["supported"] is False and "failed real-HFSS" in tri["evidence"]
    pifa = service.explain("pifa", freq_ghz=2.45)
    assert pifa["generated"] is False and pifa["starting_design"] is None
    assert "not generated" in pifa["starting_design_note"]


def test_unknown_type_is_a_not_found_error():
    with pytest.raises(AntennaError) as e:
        service.explain("nope")
    assert e.value.subcode == "UNKNOWN_TYPE"


def test_cli_explain(tmp_path):
    r = CliRunner().invoke(
        main, ["--json", "--home", str(tmp_path), "explain", "slot", "--freq", "2.45"]
    )
    assert r.exit_code == 0, r.output
    data = json.loads(r.output.strip().splitlines()[-1])
    assert data["ok"] and data["type"] == "slot" and data["starting_design"]["family"] == "slot"
