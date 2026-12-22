"""F4 HFSS variable expressions and the sweep parser/apply logic (no solver)."""

import pytest

from antenna_cli import kb
from antenna_cli.engine import parametric as p
from antenna_cli.families import get_family
from antenna_cli.schemas import Spec

FR4 = kb.get_substrate("fr4").to_substrate()


@pytest.fixture
def design():
    return get_family("patch-rect").build(Spec(freq_ghz=2.45), FR4)


def test_scale_expressions_are_identity_at_one():
    assert p.scale_expr(10.0, 2.0) == "(10.000000+2.000000)*acli_scale+2.000000"
    assert p.point_expr(10.0, 5.0, 0.0, 0.0) == (
        "(10.000000+0.000000)*acli_scale+0.000000",
        "(5.000000+0.000000)*acli_scale+0.000000",
    )


def test_parse_count_and_csv_and_combinations():
    name, values = p.parse_sweep("acli_scale=0.95:1.05:3")
    assert name == "acli_scale" and values == pytest.approx([0.95, 1.0, 1.05])
    assert p.parse_sweep("acli_er=4.2,4.4")[1] == [4.2, 4.4]
    assert p.parse_sweep("acli_h=1.5:1.5:1")[1] == [1.5]
    combos = p.combinations(("acli_scale", [1.0, 1.1]), ("acli_er", [4.4]))
    assert combos == [{"acli_scale": 1.0, "acli_er": 4.4}, {"acli_scale": 1.1, "acli_er": 4.4}]


@pytest.mark.parametrize(
    "spec",
    ["scale=1:2:3", "acli_scale", "acli_scale=1:2", "acli_scale=1:2:2.5", "x=1:2:0"],
)
def test_bad_sweeps_are_refused(spec):
    with pytest.raises(ValueError):
        p.parse_sweep(spec)


def test_apply_variables_changes_scale_and_substrate(design):
    out = p.apply_variables(design, {"acli_scale": 1.1, "acli_er": 4.6})
    assert out.params["scale"] == 1.1 and out.substrate.er == 4.6
    with pytest.raises(ValueError):
        p.apply_variables(design, {"unknown": 1})


def test_variable_values(design):
    v = p.variable_values(design)
    assert v == {"acli_scale": 1.0, "acli_er": 4.4, "acli_tand": 0.02, "acli_h": 1.524}
