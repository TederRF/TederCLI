"""End-to-end service workflows used by the GUI and the `antenna.yaml` pipeline."""

from pathlib import Path

from antenna_cli import kb, service
from antenna_cli.analysis.metrics import read_touchstone, write_touchstone
from antenna_cli.design import submit
from antenna_cli.families import get_family
from antenna_cli.jobs import run_worker
from antenna_cli.schemas import Spec
from antenna_cli.store import Store


def _design(spec=None):
    sub = kb.get_substrate("fr4").to_substrate()
    return get_family("patch-rect").build(spec or Spec(freq_ghz=2.45), sub)


def _fake_run(store):
    design = _design(Spec(freq_ghz=2.45, size_mm=(50, 50)))
    job_id = submit(store, design, engine="fake")
    assert run_worker(store, once=True) == 1
    return job_id


def test_project_init_and_run_fake(tmp_path):
    path = tmp_path / "antenna.yaml"
    spec = Spec(freq_ghz=2.45, size_mm=(50, 50), substrate="fr4")
    created = service.project_init(path, spec, name="demo", family="patch-rect")
    assert Path(created["path"]).is_file()
    summary = service.project_run(Store(tmp_path / "home"), path, engine="fake", max_evaluations=2)
    assert summary["run_id"]
    out = Path(summary["out"])
    assert (out / "REPORT.md").is_file()
    assert (out / "validation.json").is_file()
    assert (out / "manifest.json").is_file()
    assert (tmp_path / "antenna.lock.json").is_file()
    assert summary["validation"]["simulated"] is False


def test_validate_run_manifest_and_report(tmp_path):
    store = Store(tmp_path / "home")
    job_id = _fake_run(store)
    report = service.validate_run(store, job_id)
    assert {g["id"] for g in report["validation"]["gates"]} == {
        "input",
        "pre_solve",
        "solve_quality",
        "result",
        "robustness",
    }
    assert report["manifest"]["ok"] is True
    info = service.manifest_for_run(store, job_id)
    assert info["manifest"]["design_hash"].startswith("sha256:")
    out = tmp_path / "report.md"
    service.report_for_run(store, job_id, out)
    assert "Antenna run report" in out.read_text(encoding="utf-8")


def test_runs_export_replay_cleanup_and_compare(tmp_path):
    store = Store(tmp_path / "home")
    job_id = _fake_run(store)
    export_dir = tmp_path / "export"
    exported = service.runs_export(store, job_id, export_dir)
    assert "validation.json" in exported["files"] and (export_dir / "design.json").is_file()
    replayed = service.runs_replay(store, job_id, engine="fake", wait=True)
    assert replayed["job"]["state"] == "done"
    dry = service.runs_cleanup(store, older_than_days=0.0)
    assert dry["dry_run"] is True and dry["count"] >= 2
    # measured comparison against a copy of the same trace
    run_dir = store.run_dir_for(job_id)
    freq, s11 = read_touchstone(run_dir / "results.s1p")
    measured = tmp_path / "measured.s1p"
    write_touchstone(measured, freq, s11)
    comparison = service.compare_measured(store, job_id, measured)
    assert comparison["rms_s11_error_db"] < 1e-6
    deleted = service.runs_cleanup(store, older_than_days=0.0, yes=True)
    assert deleted["count"] >= 2


def test_family_test_and_schema_contract():
    assert service.family_test("patch-rect")["ok"] is True
    triangular = service.family_test("patch-triangular")
    assert triangular["supported"] is False and triangular["ok"] is False
    schema = service.schema_dump()
    assert {"ValidationReport", "RunManifest", "Spec", "Design"} <= set(schema)
