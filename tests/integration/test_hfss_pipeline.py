"""Every solving command, end to end, on real Ansys HFSS. Opt in with `pytest --run-hfss`.

One store is shared by the module so the HFSS solve cache and desktop reuse keep the suite
to a handful of real solves. Preconditions: no AEDT session running (the fixture refuses to
start otherwise instead of stopping someone's session).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from antenna_cli import service
from antenna_cli.analysis.metrics import read_touchstone
from antenna_cli.cli import main
from antenna_cli.engine.aedt_session import discover_sessions
from antenna_cli.errors import AntennaError
from antenna_cli.manifest import verify_manifest
from antenna_cli.store import Store

pytestmark = pytest.mark.hfss
SILHOUETTE = Path(__file__).resolve().parents[1] / "golden" / "families" / "silhouette.png"


def cli(home: Path, *args: str) -> tuple[int, dict]:
    r = CliRunner().invoke(main, ["--json", "--home", str(home), *args], catch_exceptions=False)
    lines = [ln for ln in r.output.strip().splitlines() if ln.startswith("{")]
    return r.exit_code, json.loads(lines[-1]) if lines else {}


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if discover_sessions():
        pytest.skip("an AEDT session is already running; close it first")
    path = tmp_path_factory.mktemp("hfss_pipeline") / "home"
    yield path
    assert discover_sessions() == [], "the suite left an AEDT session running"


@pytest.fixture(scope="module")
def solved(home: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """One untuned 2.45 GHz FR-4 patch, solved by HFSS through `sim submit`."""
    design = tmp_path_factory.mktemp("design") / "patch.json"
    code, _ = cli(
        home, "design", "new", "--freq", "2.45", "--family", "patch-rect", "--substrate", "fr4",
        "--size", "50x50", "--out", str(design),
    )  # fmt: skip
    assert code == 0
    code, data = cli(home, "sim", "submit", str(design), "--wait", "--timeout", "1800")
    assert code == 0 and data["job"]["state"] == "done", data
    return {"design": design, "job": data["job"]["id"]}


def test_results_are_real_hfss_evidence(home, solved):
    code, res = cli(home, "sim", "results", solved["job"])
    assert code == 0
    v, m = res["verdict"], res["metrics"]
    assert v["simulated"] is True and v["engine"] == "hfss"
    assert 2.2 < m["f0_ghz"] < 2.7
    assert m["converged_delta_s"] is not None and m["converged_delta_s"] <= 0.03
    assert {"results.s1p", "hfss_native.s1p", "messages.json", "validation.txt"} <= set(
        res["files"]
    )
    run_dir = Path(res["run_dir"])
    ours, native = (
        read_touchstone(run_dir / "results.s1p"),
        read_touchstone(run_dir / "hfss_native.s1p"),
    )
    assert ours[0].size == native[0].size  # our export and HFSS's agree on the sweep


def test_validate_manifest_and_report(home, solved, tmp_path):
    code, data = cli(home, "validate", "--run", solved["job"])
    assert code in (0, 7)
    gates = {g["id"] for g in data["validation"]["gates"]}
    assert gates == {"input", "pre_solve", "solve_quality", "result", "robustness"}
    assert data["validation"]["simulated"] is True
    store = Store(home)
    assert verify_manifest(store.run_dir_for(solved["job"]))["ok"] is True
    info = service.manifest_for_run(store, solved["job"])
    assert info["manifest"]["engine"]["name"] == "hfss"
    assert info["manifest"]["engine"]["aedt_version"]
    out = tmp_path / "report.md"
    service.report_for_run(store, solved["job"], out)
    assert "Antenna run report" in out.read_text(encoding="utf-8")


def test_plots_history_export_and_compare(home, solved, tmp_path):
    store = Store(home)
    job = solved["job"]
    for kind in ("s11", "smith"):
        code, data = cli(
            home, "analyze", "plot", job, "--kind", kind, "--out", str(tmp_path / f"{kind}.png")
        )
        assert code == 0 and Path(data["file"]).stat().st_size > 1000
    exported = service.runs_export(store, job, tmp_path / "export")
    assert "validation.json" in exported["files"]
    # HFSS's own Touchstone export, compared with ours: the same solve, so no error.
    native = store.run_dir_for(job) / "hfss_native.s1p"
    cmp = service.compare_measured(store, job, native)
    assert cmp["rms_s11_error_db"] < 0.05
    assert service.runs_best(store, 2.45)["best"][0]["id"] == job


def test_fab_export_refuses_a_failing_design_then_writes_on_request(home, solved, tmp_path):
    store = Store(home)
    code, res = cli(home, "sim", "results", solved["job"])
    if not res["verdict"]["passed"]:
        with pytest.raises(AntennaError) as e:
            service.export_fab_run(store, solved["job"], tmp_path / "fab")
        assert e.value.subcode == "SPEC_NOT_MET"
    man = service.export_fab_run(store, solved["job"], tmp_path / "fab2", allow_failing=True)
    assert any(f.endswith(".gbr") or f.endswith(".gtl") for f in man["files"])


def test_replay_hits_the_solve_cache(home, solved):
    store = Store(home)
    replay = service.runs_replay(store, solved["job"], wait=True)
    assert replay["job"]["state"] == "done"
    notes = json.loads((store.run_dir_for(replay["job"]["id"]) / "metrics.json").read_text())
    assert notes["engine"] == "hfss"


def test_tune_reaches_spec_with_fine_verification(home, solved):
    code, data = cli(home, "tune", str(solved["design"]), "--max-iter", "6")
    res = data["result"]
    assert res["simulated"] is True
    assert code == (0 if res["passed"] else 7)
    assert res["passed"], res["reason"]
    assert "fine-mesh" in res["reason"]
    solved["tuned_run"] = res["best_run"]


def test_yield_study_attaches_to_the_run(home, solved):
    run = solved.get("tuned_run") or solved["job"]
    code, data = cli(home, "yield", "--run", run, "--samples", "3", "--min-yield", "0.0")
    res = data["result"]
    assert code == 0 and res["simulated"] is True and res["samples_completed"] == 3
    assert res["f0_ghz"]["p95"] >= res["f0_ghz"]["p5"]
    report = service.validate_run(Store(home), run)["validation"]
    robust = next(g for g in report["gates"] if g["id"] == "robustness")
    assert next(c for c in robust["checks"] if c["id"] == "tolerance_yield")["status"] == "pass"


def test_bench_patch_case(home):
    code, data = cli(home, "bench", "--only", "patch-fr4-2g45")
    case = data["result"]["cases"][0]
    assert data["result"]["simulated"] is True
    assert {c["name"] for c in case["checks"]} >= {
        "converged",
        "passive",
        "resonance",
        "f0_vs_reference",
    }
    assert code == (0 if data["result"]["passed"] else 7)
    assert data["result"]["passed"], case["checks"]


def test_optimize_two_evaluations(home, solved, tmp_path):
    out = tmp_path / "best.json"
    code, data = cli(
        home, "optimize", str(solved["design"]), "--optimizer", "nelder-mead",
        "--max-evaluations", "2", "--out", str(out),
    )  # fmt: skip
    assert code == 0 and data["evaluations"] == 2 and out.is_file()
    assert all(h["validation"] in {"pass", "warn", "fail", "not_run"} for h in data["history"])


def test_image_design_solves(home, tmp_path):
    design = tmp_path / "image.json"
    code, data = cli(
        home, "design", "new", "--freq", "2.45", "--size", "60x60", "--substrate", "fr4",
        "--image", str(SILHOUETTE), "--role", "ground-cut", "--out", str(design),
    )  # fmt: skip
    assert code == 0 and data["family"] == "image-ground-cut"
    code, data = cli(home, "sim", "submit", str(design), "--wait", "--timeout", "1800")
    assert code == 0 and data["job"]["state"] == "done"
