"""C9: Gerber/DXF import into the Design schema, solver-free."""

import pytest

from antenna_cli import kb
from antenna_cli.design import save_design
from antenna_cli.fab.export import write_gerber_layer, write_outline_layer
from antenna_cli.fab.import_cad import import_gerber
from antenna_cli.families import get_family
from antenna_cli.geometry import from_models
from antenna_cli.schemas import Spec

FR4 = kb.get_substrate("fr4").to_substrate()


def _design():
    return get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)


def test_own_export_round_trips_through_design_json(tmp_path):
    d = _design()
    save_design(d, tmp_path / "design.json")
    assert import_gerber(tmp_path) == d


def test_foreign_gerber_layers_rebuild_copper(tmp_path):
    d = _design()
    write_gerber_layer(tmp_path / "top.gtl", from_models(d.layers["top"]))
    write_gerber_layer(tmp_path / "bottom.gbl", from_models(d.layers["bottom"]))
    write_outline_layer(tmp_path / "board-Edge_Cuts.gko", d.board_mm)
    imported = import_gerber(tmp_path, substrate_id="fr4", freq_ghz=2.45)
    assert imported.family == "imported"
    assert imported.board_mm == d.board_mm
    for layer in ("top", "bottom"):
        original = from_models(d.layers[layer]).area
        rebuilt = from_models(imported.layers[layer]).area
        assert rebuilt == pytest.approx(original, rel=1e-6)
    assert 0 < imported.port.x_mm < imported.board_mm[0]
    assert any("feed position estimated" in n for n in imported.notes)


def test_missing_layers_are_a_clean_error(tmp_path):
    with pytest.raises(Exception) as e:
        import_gerber(tmp_path)
    assert "layers" in str(e.value)
