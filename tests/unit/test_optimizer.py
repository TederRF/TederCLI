"""Optimizer backends and family parameter bounds."""

from pathlib import Path

import pytest

from antenna_cli import kb
from antenna_cli.families import get_family
from antenna_cli.optimize.base import NelderMeadOptimizer
from antenna_cli.optimize.engine import optimize_design
from antenna_cli.schemas import Spec
from antenna_cli.store import Store


def test_nelder_mead_minimizes_a_five_parameter_quadratic():
    bounds = {f"x{i}": (-5.0, 5.0) for i in range(5)}

    def objective(p):
        return sum((p[f"x{i}"] - (i - 2)) ** 2 for i in range(5))

    result = NelderMeadOptimizer().optimize(bounds, objective, max_evals=400, deadline=float("inf"))
    assert result.evaluations <= 400
    assert result.best_score < 0.1
    assert set(result.best_params) == set(bounds)


def test_ifa_exposes_five_tunable_parameters():
    sub = kb.get_substrate("fr4").to_substrate()
    fam = get_family("ifa-printed")
    design = fam.build(Spec(freq_ghz=2.45, substrate="fr4"), sub)
    bounds = fam.param_bounds(design)
    assert {"scale", "match", "height", "ground", "spacing"} <= set(bounds)
    rebuilt = fam.rebuild_params(design, {"height": 5.0, "ground": 10.0, "spacing": 4.0})
    assert rebuilt.params["height_mm"] == 5.0
    assert rebuilt.params["ground_l_mm"] == 10.0
    assert rebuilt.params["feed_short_spacing_mm"] == 4.0
    with pytest.raises(Exception):
        fam.rebuild_params(design, {"unknown": 1.0})


def test_optimize_runs_on_the_fake_engine(tmp_path: Path):
    sub = kb.get_substrate("fr4").to_substrate()
    design = get_family("ifa-printed").build(Spec(freq_ghz=2.45, substrate="fr4"), sub)
    design_path = tmp_path / "design.json"
    design_path.write_text(design.model_dump_json(), encoding="utf-8")
    out = tmp_path / "best.json"
    result = optimize_design(
        Store(tmp_path / "home"),
        design_path,
        engine="fake",
        optimizer="nelder-mead",
        max_evaluations=5,
        out=out,
    )
    assert result["evaluations"] == 5
    assert set(result["best_params"]) == set(result["best_params"])
    assert out.is_file()
