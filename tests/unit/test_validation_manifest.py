"""Phase A: evidence gates, physics sanity, manifests and idempotent submission."""

import json

import numpy as np
import pytest

from antenna_cli import design as design_mod
from antenna_cli import kb
from antenna_cli.analysis.metrics import compute_metrics, evaluate
from antenna_cli.engine.fake import response
from antenna_cli.families import get_family
from antenna_cli.jobs import run_worker
from antenna_cli.manifest import (
    read_manifest,
    verify_manifest,
    write_input_manifest,
    write_manifest,
)
from antenna_cli.profile import STUDENT
from antenna_cli.schemas import Spec
from antenna_cli.store import Store
from antenna_cli.validation import build_report, design_report, physics_checks


def _design(name="d"):
    sub = kb.get_substrate("fr4").to_substrate()
    return (
        get_family("patch-rect").build(Spec(freq_ghz=2.45), sub).model_copy(update={"name": name})
    )


def _metrics(spec, freq, s11, **kw):
    return compute_metrics(freq, s11, spec, engine="hfss", **kw)


def test_physics_checks_reject_nan_and_non_passive():
    f = np.linspace(2.0, 3.0, 101)
    good = response(f, 2.45, 10.0, 1.0)
    spec = Spec(freq_ghz=2.45)
    m = _metrics(spec, f, good)
    ids = {c.id: c.status for c in physics_checks(f, good, m, farfield=False)}
    assert ids["finite_sparams"] == "pass" and ids["frequency_grid"] == "pass"
    assert ids["passive_s11"] == "pass"
    bad = good.astype(complex)
    bad[10] = 3.0 + 0j
    ids = {c.id: c.status for c in physics_checks(f, bad, m, farfield=False)}
    assert ids["passive_s11"] == "fail"
    nan = good.astype(complex)
    nan[5] = np.nan + 0j
    ids = {c.id: c.status for c in physics_checks(f, nan, m, farfield=False)}
    assert ids["finite_sparams"] == "fail"


def test_unconverged_run_cannot_pass_validation():
    f = np.linspace(2.0, 3.0, 201)
    s11 = response(f, 2.45, 10.0, 1.0)
    spec = Spec(freq_ghz=2.45)
    d = _design()
    m = _metrics(spec, f, s11, delta_s=0.065)
    v = evaluate(spec, m, f, s11, simulated=True)
    report = build_report(
        run_id="r", design=d, metrics=m, verdict=v, freq_ghz=f, s11=s11, profile=STUDENT
    )
    gates = {g.id: g.status for g in report.gates}
    assert gates["solve_quality"] == "fail" and report.overall == "fail"


def test_fake_result_is_not_simulated_evidence():
    f = np.linspace(2.0, 3.0, 201)
    s11 = response(f, 2.45, 10.0, 1.0)
    spec = Spec(freq_ghz=2.45)
    m = _metrics(spec, f, s11)
    v = evaluate(spec, m, f, s11, simulated=False)
    report = build_report(
        run_id="f", design=_design(), metrics=m, verdict=v, freq_ghz=f, s11=s11, profile=STUDENT
    )
    assert report.simulated is False
    assert report.overall == "not_run"
    assert {g.id: g.status for g in report.gates}["solve_quality"] == "not_run"


def test_design_report_has_pre_solve_gates():
    report = design_report(_design(), STUDENT)
    assert {g.id for g in report.gates} == {"input", "pre_solve"}
    assert report.overall in {"pass", "warn", "fail"}


def test_manifest_hashes_and_detects_tampering(tmp_path):
    run_dir = tmp_path / "runs" / "r1"
    run_dir.mkdir(parents=True)
    design = _design()
    (run_dir / "design.json").write_text(design.model_dump_json(), encoding="utf-8")
    (run_dir / "metrics.json").write_text("{}", encoding="utf-8")
    request = {"command": "test"}
    write_input_manifest(
        run_dir, run_id="r1", design=design, request=request, profile=STUDENT, engine="fake"
    )
    assert (run_dir / "manifest.input.json").is_file()
    manifest = write_manifest(
        run_dir,
        run_id="r1",
        design=design,
        request=request,
        profile=STUDENT,
        engine="fake",
        mesh={},
        timing={},
        validation=None,
    )
    assert manifest.design_hash.startswith("sha256:")
    assert verify_manifest(run_dir)["ok"] is True
    (run_dir / "metrics.json").write_text('{"tampered": true}', encoding="utf-8")
    bad = verify_manifest(run_dir)
    assert bad["ok"] is False and bad["mismatches"][0]["path"] == "metrics.json"
    assert read_manifest(run_dir) is not None


def test_fake_worker_writes_validation_and_manifest(tmp_path):
    store = Store(tmp_path / "home")
    design = _design()
    job_id = design_mod.submit(store, design, engine="fake", request_id="req-1")
    # Same request id is idempotent and does not create a second job.
    assert design_mod.submit(store, design, engine="fake", request_id="req-1") == job_id
    assert run_worker(store, once=True) == 1
    run_dir = store.run_dir_for(job_id)
    assert (run_dir / "validation.json").is_file()
    assert (run_dir / "manifest.json").is_file()
    assert verify_manifest(run_dir)["ok"] is True
    report = json.loads((run_dir / "validation.json").read_text())
    assert report["simulated"] is False
    assert report["overall"] in {"fail", "not_run"}
    run = store.get_run(job_id)
    assert run["validation"]["overall"] == report["overall"]


def test_unsupported_family_is_rejected_by_the_pipeline():
    from antenna_cli.errors import AntennaError

    with pytest.raises(AntennaError) as exc:
        design_mod.create_design(Spec(freq_ghz=2.45), family_id="patch-triangular")
    assert exc.value.subcode == "UNSUPPORTED_FAMILY"
