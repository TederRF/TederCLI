"""Tolerance/yield study (gate 4) on the fake engine, plus the sampling and etch helpers."""

import json

import numpy as np
import pytest
from click.testing import CliRunner

from antenna_cli import robustness as rb
from antenna_cli import service
from antenna_cli.cli import main
from antenna_cli.design import create_design, save_design
from antenna_cli.errors import AntennaError
from antenna_cli.geometry import from_models
from antenna_cli.schemas import Spec
from antenna_cli.store import Store
from antenna_cli.tune import tune


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "home")


@pytest.fixture
def tuned(store):
    spec = Spec(freq_ghz=2.45, size_mm=(80.0, 80.0), substrate="fr4", f0_tol_pct=2.0)
    result = tune(store, create_design(spec, family_id="patch-rect").design, engine="fake")
    assert result.passed
    return result


def test_latin_hypercube_has_one_point_per_stratum():
    pts = rb.latin_hypercube(10, 4, seed=3)
    assert pts.shape == (10, 4) and pts.min() >= -1 and pts.max() <= 1
    for d in range(4):
        strata = np.floor((pts[:, d] + 1) / 2 * 10).astype(int)
        assert sorted(strata) == list(range(10))


def test_perturb_keeps_geometry_and_port_contact(tuned):
    d = tuned.best_design
    v = rb.perturb(d, np.array([1.0, -1.0, 0.0, -1.0]), rb.Tolerances(), 0)
    assert v.substrate.er == pytest.approx(d.substrate.er * 1.03)
    assert v.substrate.h_mm == pytest.approx(d.substrate.h_mm * 0.95)
    assert v.params == d.params  # nominal geometry: not re-synthesised
    top0, top1 = from_models(d.layers["top"]), from_models(v.layers["top"])
    assert top1.area < top0.area  # under-etched copper
    assert top1.bounds[1] == pytest.approx(0.0)  # trace still reaches the port edge y = 0
    assert rb.perturb(d, np.zeros(4), rb.Tolerances(), 1).layers == d.layers


def test_bad_tolerances_are_refused():
    with pytest.raises(AntennaError):
        rb.Tolerances(er_pct=-1)
    with pytest.raises(AntennaError):
        rb.latin_hypercube(0, 4)


def test_yield_study_of_a_run_updates_its_validation(store, tuned):
    res = service.yield_study(store, run_id=tuned.best_job_id, engine="fake", samples=8)
    assert res["samples_completed"] == 8 and 0 <= res["yield"] <= 1
    assert res["f0_ghz"]["p95"] > res["f0_ghz"]["p5"]  # er/h spread moves the resonance
    run_dir = store.run_dir_for(tuned.best_job_id)
    assert json.loads((run_dir / rb.RESULT_FILE).read_text())["samples_completed"] == 8
    report = service.validate_run(store, tuned.best_job_id)["validation"]
    robust = next(g for g in report["gates"] if g["id"] == "robustness")
    check = next(c for c in robust["checks"] if c["id"] == "tolerance_yield")
    assert check["status"] == "warn"  # fake engine: never counted as evidence
    assert "test-double" in check["message"]


def test_zero_tolerance_gives_full_yield(store, tuned, tmp_path):
    path = tmp_path / "d.json"
    save_design(tuned.best_design, path)
    res = service.yield_study(
        store,
        design_path=path,
        engine="fake",
        samples=3,
        er_pct=0,
        h_pct=0,
        tand_pct=0,
        etch_mm=0,
        out=tmp_path / "y.json",
    )
    assert res["yield"] == 1.0 and res["meets_min_yield"]
    assert (tmp_path / "y.json").is_file()


def test_target_must_be_design_or_run(store):
    with pytest.raises(AntennaError) as e:
        service.yield_study(store)
    assert e.value.subcode == "BAD_TARGET"


def test_cli_yield_exit_code(store, tuned):
    home = str(store.home)
    r = CliRunner().invoke(
        main,
        [
            "--json",
            "--home",
            home,
            "yield",
            "--run",
            tuned.best_job_id,
            "--engine",
            "fake",
            "--samples",
            "4",
            "--er-tol",
            "15",
            "--min-yield",
            "1.0",
        ],
    )
    data = json.loads(r.output.strip().splitlines()[-1])
    assert data["ok"] and data["result"]["samples_completed"] == 4
    assert r.exit_code == (0 if data["result"]["meets_min_yield"] else 7)
