"""Optimizer backends and family parameter bounds."""

import pytest

from antenna_cli import kb
from antenna_cli.families import get_family
from antenna_cli.optimize.base import NelderMeadOptimizer
from antenna_cli.schemas import Spec


def test_nelder_mead_minimizes_a_five_parameter_quadratic():
    bounds = {f"x{i}": (-5.0, 5.0) for i in range(5)}

    def objective(p):
        return sum((p[f"x{i}"] - (i - 2)) ** 2 for i in range(5))

    result = NelderMeadOptimizer().optimize(bounds, objective, max_evals=400, deadline=float("inf"))
    assert result.evaluations <= 400
    assert result.best_score < 0.1
    assert set(result.best_params) == set(bounds)


def test_family_bounds_and_rebuild_reject_unknown_parameters():
    sub = kb.get_substrate("fr4").to_substrate()
    fam = get_family("patch-rect")
    design = fam.build(Spec(freq_ghz=2.45, substrate="fr4"), sub)
    bounds = fam.param_bounds(design)
    assert {"scale", "match"} <= set(bounds)
    rebuilt = fam.rebuild_params(design, {"scale": 1.05})
    assert rebuilt.params["scale"] == 1.05
    with pytest.raises(Exception):
        fam.rebuild_params(design, {"unknown": 1.0})
