"""Evidence gates and physics sanity on recorded HFSS curves; manifest hashing."""

import numpy as np
import pytest

from antenna_cli import design as design_mod
from antenna_cli import kb
from antenna_cli.analysis.metrics import compute_metrics, evaluate
from antenna_cli.errors import AntennaError
from antenna_cli.families import get_family
from antenna_cli.manifest import (
    read_manifest,
    verify_manifest,
    write_input_manifest,
    write_manifest,
)
from antenna_cli.profile import ANS_YS
from antenna_cli.schemas import Spec
from antenna_cli.validation import build_report, design_report, physics_checks
from hfss_data import curve, meta


def _design(name="d"):
    sub = kb.get_substrate("fr4").to_substrate()
    return (
        get_family("patch-rect").build(Spec(freq_ghz=2.45), sub).model_copy(update={"name": name})
    )


def test_physics_checks_pass_a_real_solve_and_reject_corrupted_data():
    f, good = curve("patch_shorted_fine_converged")
    spec = Spec(freq_ghz=2.45)
    m = compute_metrics(f, good, spec, engine="hfss")
    ids = {c.id: c.status for c in physics_checks(f, good, m, farfield=False)}
    assert ids["finite_sparams"] == "pass" and ids["frequency_grid"] == "pass"
    assert ids["passive_s11"] == "pass"
    bad = good.copy()
    bad[10] = 3.0 + 0j  # |S11| > 1 is impossible for a passive antenna
    ids = {c.id: c.status for c in physics_checks(f, bad, m, farfield=False)}
    assert ids["passive_s11"] == "fail"
    nan = good.copy()
    nan[5] = np.nan + 0j
    ids = {c.id: c.status for c in physics_checks(f, nan, m, farfield=False)}
    assert ids["finite_sparams"] == "fail"


def test_recorded_unconverged_run_fails_validation():
    name = "patch_rect_tuned_unconverged"
    f, s11 = curve(name)
    spec = Spec(freq_ghz=2.45)
    m = compute_metrics(f, s11, spec, engine="hfss", delta_s=meta(name)["converged_delta_s"])
    v = evaluate(spec, m, f, s11, simulated=True)
    report = build_report(
        run_id="r", design=_design(), metrics=m, verdict=v, freq_ghz=f, s11=s11, profile=ANS_YS
    )
    gates = {g.id: g.status for g in report.gates}
    assert gates["solve_quality"] == "fail" and report.overall == "fail"


def test_recorded_converged_run_passes_required_gates():
    name = "patch_shorted_fine_converged"
    f, s11 = curve(name)
    sub = kb.get_substrate("fr4").to_substrate()
    design = get_family("patch-shorted").build(Spec(freq_ghz=2.45, size_mm=(50, 30)), sub)
    rec = meta(name)
    m = compute_metrics(
        f,
        s11,
        design.spec,
        engine="hfss",
        delta_s=rec["converged_delta_s"],
        mesh_elements=rec["mesh_elements"],
    )
    v = evaluate(design.spec, m, f, s11, simulated=True, max_delta_s=0.01)
    report = build_report(
        run_id="r",
        design=design,
        metrics=m,
        verdict=v,
        freq_ghz=f,
        s11=s11,
        profile=ANS_YS,
        fine=True,
    )
    gates = {g.id: g.status for g in report.gates}
    assert gates["result"] == "pass" and gates["solve_quality"] in {"pass", "warn"}
    assert report.overall in {"pass", "warn"}


def test_design_report_has_pre_solve_gates():
    report = design_report(_design(), ANS_YS)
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
        run_dir, run_id="r1", design=design, request=request, profile=ANS_YS, engine="hfss"
    )
    assert (run_dir / "manifest.input.json").is_file()
    manifest = write_manifest(
        run_dir,
        run_id="r1",
        design=design,
        request=request,
        profile=ANS_YS,
        engine="hfss",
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


@pytest.mark.parametrize("removed", ["patch-triangular", "patch-e-shaped"])
def test_families_that_failed_hfss_validation_are_gone(removed):
    with pytest.raises(AntennaError) as exc:
        design_mod.create_design(Spec(freq_ghz=2.45), family_id=removed)
    assert exc.value.subcode == "UNKNOWN_FAMILY"
