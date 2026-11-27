import hashlib
import json
from pathlib import Path

import pytest

from antenna_cli import kb, service
from antenna_cli.design import submit
from antenna_cli.errors import AntennaError
from antenna_cli.fab import export_fab
from antenna_cli.fab.export import read_back_area
from antenna_cli.families import get_family
from antenna_cli.geometry import from_models
from antenna_cli.jobs import wait_for_job
from antenna_cli.schemas import Spec, Verdict
from antenna_cli.store import Store

FR4 = kb.get_substrate("fr4").to_substrate()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "home")


def _run(store, family="slot", **kw):
    d = get_family(family).build(Spec(freq_ghz=2.45, **kw), FR4)
    return wait_for_job(store, submit(store, d, engine="fake"))["id"], d


def test_fab_export_round_trip(store, tmp_path):
    run_id, d = _run(store)
    rd = store.run_dir_for(run_id)
    verdict = Verdict.model_validate_json((rd / "verdict.json").read_text())
    with pytest.raises(AntennaError) as e:
        export_fab(d, verdict, run_id, tmp_path / "fab")
    assert e.value.subcode == "NOT_SIMULATED"
    with pytest.raises(AntennaError) as e:
        export_fab(d, verdict, run_id, tmp_path / "fab", allow_unsimulated=True)
    assert e.value.subcode == "SPEC_NOT_MET"  # untuned fake run fails its spec
    man = export_fab(
        d, verdict, run_id, tmp_path / "fab", allow_unsimulated=True, allow_failing=True
    )
    out = tmp_path / "fab"
    for layer in ("top", "bottom"):
        assert man["readback"][layer]["relative_error"] < 0.002
    gtl = next(out.glob("*.gtl"))
    assert read_back_area(gtl) == pytest.approx(from_models(d.layers["top"]).area, rel=0.002)
    gbl = next(out.glob("*.gbl"))  # ground with a slot hole: dark minus clear
    assert read_back_area(gbl) == pytest.approx(from_models(d.layers["bottom"]).area, rel=0.002)
    notes = (out / "FABRICATION_NOTES.md").read_text()
    assert "WARNING" in notes and "TEST DOUBLE" in notes and "did NOT meet" in notes
    import ezdxf

    doc = ezdxf.readfile(next(out.glob("*.dxf")))
    layers = {e.dxf.layer for e in doc.modelspace()}
    assert layers == {"TOP_COPPER", "BOTTOM_COPPER", "OUTLINE"}
    bom = (out / "bom.csv").read_text()
    assert "PCB" in bom and "SMA" in bom
    assert set(json.loads((out / "manifest.json").read_text())["files"]) >= {
        "bom.csv",
        "FABRICATION_NOTES.md",
    }


def test_plots_are_written_and_deterministic(store, tmp_path):
    run_id, _ = _run(store, "patch-rect")
    a = service.analyze_plot(store, run_id, "s11", tmp_path / "a.svg")
    b = service.analyze_plot(store, run_id, "s11", tmp_path / "b.svg")
    h = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()  # noqa: E731
    assert h(a["file"]) == h(b["file"])
    assert (tmp_path / "a.svg").stat().st_size > 1000
    smith = service.analyze_plot(store, run_id, "smith", tmp_path / "s.png")
    assert Path(smith["file"]).read_bytes()[:8].startswith(b"\x89PNG")
    with pytest.raises(AntennaError) as e:
        service.analyze_plot(store, run_id, "pattern2d")
    assert e.value.subcode == "NO_FARFIELD"
    with pytest.raises(AntennaError):
        service.analyze_plot(store, run_id, "nope")


def test_pattern_plots_from_farfield_data(store, tmp_path):
    run_id, _ = _run(store, "patch-rect")
    rd = store.run_dir_for(run_id)
    theta = list(range(0, 181, 5))
    phi = list(range(0, 361, 10))
    grid = [[2.0 - abs(t - 90) / 30 for t in theta] for _ in phi]
    (rd / "farfield.json").write_text(
        json.dumps(
            {
                "grid": {"theta_deg": theta, "phi_deg": phi, "gain_dbi": grid},
                "cuts": {"phi=0": {"theta_deg": theta, "gain_dbi": grid[0]}},
            }
        )
    )
    assert service.analyze_plot(store, run_id, "pattern2d", tmp_path / "p2.png")["file"]
    assert service.analyze_plot(store, run_id, "pattern3d", tmp_path / "p3.png")["file"]


def test_compare_and_best(store):
    a, _ = _run(store, "patch-rect")
    b, _ = _run(store, "slot")
    c = service.runs_compare(store, a, b)
    assert c["a"]["family"] == "patch-rect" and c["b"]["family"] == "slot"
    assert "f0_ghz" in c["metrics"] and c["params"]
    best = service.runs_best(store, 2.45, tol_pct=10)
    assert len(best["best"]) == 2
    assert service.runs_best(store, 2.45, simulated_only=True)["best"] == []


def test_analysis_runs_while_a_job_is_solving(store, monkeypatch):
    """Read-only analysis must work while the worker holds a running job."""
    done, _ = _run(store, "patch-rect")
    d = get_family("slot").build(Spec(freq_ghz=2.45), FR4)
    job = submit(store, d, engine="fake")
    from antenna_cli.engine import fake

    seen = {}
    orig = fake.FakeEngine.solve

    def during(self, *a, **kw):
        seen["state"] = store.get_job(job)["state"]
        seen["best"] = service.runs_best(store, 2.45, tol_pct=10)["best"]
        seen["metrics"] = service.analyze_metrics(store, done)
        return orig(self, *a, **kw)

    monkeypatch.setattr(fake.FakeEngine, "solve", during)
    wait_for_job(store, job)
    assert seen["state"] == "running"
    assert seen["best"][0]["id"] == done
    assert seen["metrics"]["run"] == done


def test_results_of_unfinished_job_are_refused(store):
    d = get_family("slot").build(Spec(freq_ghz=2.45), FR4)
    job = submit(store, d, engine="fake")
    with pytest.raises(AntennaError) as e:
        service.sim_results(store, job)
    assert e.value.code == 6
