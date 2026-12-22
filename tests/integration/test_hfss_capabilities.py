"""Real-HFSS acceptance for F1 (capability probe), F4 (parametric geometry), C3/C10 metrics.

Run with `pytest --run-hfss` on a licensed machine with no AEDT session already open.
"""

from __future__ import annotations

import time

import pytest
from tests.hfss_data import meta

from antenna_cli import kb, service
from antenna_cli.analysis.metrics import compute_metrics
from antenna_cli.engine.aedt_session import discover_sessions
from antenna_cli.engine.hfss import HfssSolver
from antenna_cli.families import get_family
from antenna_cli.profile import ANS_YS
from antenna_cli.schemas import BoundaryRecipe, Spec
from antenna_cli.store import Store

pytestmark = pytest.mark.hfss
GOLDEN = meta("patch_rect_tuned_unconverged")


@pytest.fixture(scope="module")
def clean_machine():
    if discover_sessions():
        pytest.skip("an AEDT session is already running; close it first")
    yield
    assert discover_sessions() == [], "the test left an AEDT session running"


def _design():
    return get_family("patch-rect").build(
        Spec(freq_ghz=2.45), kb.get_substrate("fr4").to_substrate()
    )


def test_capability_probe_and_cache(tmp_path, clean_machine):
    store = Store(tmp_path / "home")
    report = service.hfss_capabilities(store, refresh=True)
    features = {f["feature"] for f in report["features"]}
    assert features == {
        "optimetrics_parametric",
        "optimetrics_optimization",
        "febi",
        "pml",
        "floquet_port",
        "sbr_plus",
        "sar",
    }
    assert all(f["state"] in {"available", "not_available", "error"} for f in report["features"])
    assert (store.home / "capabilities.json").is_file()
    t0 = time.perf_counter()
    cached = service.hfss_capabilities(store)
    assert cached["cached"] is True and time.perf_counter() - t0 < 1.0


def test_parametric_model_matches_literal_model(tmp_path, clean_machine):
    """F4-T1: geometry/substrate written as HFSS variables at nominal."""
    run_dir = tmp_path / "parametric"
    solver = HfssSolver(ANS_YS, parametric=True)
    result = solver.run(_design(), run_dir, farfield=False, fine=False, log=lambda _m: None)
    spec = _design().spec
    metrics = compute_metrics(result.freq_ghz, result.s11, spec, engine="hfss")
    assert abs(metrics.f0_ghz - GOLDEN["f0_ghz"]) / GOLDEN["f0_ghz"] * 100 <= 0.5
    assert abs(metrics.s11_at_f0_db - GOLDEN["s11_at_f0_db"]) <= 1.0


def test_farfield_quantities_are_physical(tmp_path, clean_machine):
    """C3-T3: realized gain <= gain <= directivity from the same far-field grid."""
    run_dir = tmp_path / "farfield"
    solver = HfssSolver(ANS_YS)
    result = solver.run(_design(), run_dir, farfield=True, fine=False, log=lambda _m: None)
    assert result.directivity_dbi is not None and result.realized_gain_dbi is not None
    assert result.gain_dbi is not None
    assert result.realized_gain_dbi <= result.gain_dbi + 0.2 <= result.directivity_dbi + 0.4
    assert result.efficiency is not None and 0 < result.efficiency <= 1
    assert result.total_efficiency is not None
    assert (run_dir / "farfield.json").is_file()
    summary = result.farfield["summary"]
    assert summary["hpbw_e_deg"] and summary["front_to_back_db"] is not None


def test_q_metrics_on_real_patch(tmp_path, clean_machine):
    run_dir = tmp_path / "q"
    solver = HfssSolver(ANS_YS)
    result = solver.run(_design(), run_dir, farfield=False, fine=False, log=lambda _m: None)
    metrics = compute_metrics(result.freq_ghz, result.s11, _design().spec, engine="hfss")
    assert metrics.q_factor and metrics.q_factor > 1
    assert metrics.q_bandwidth_mhz and metrics.q_bandwidth_mhz > 0


def test_wave_port_matches_lumped_port(tmp_path, clean_machine):
    """C2-T2: edge wave port on the same patch, same resonance within 1 %."""
    base = _design()
    wave = base.model_copy(
        update={
            "port": base.port.model_copy(
                update={"kind": "wave", "height_mm": 6 * base.substrate.h_mm}
            )
        }
    )
    run_dir = tmp_path / "wave"
    result = HfssSolver(ANS_YS).run(wave, run_dir, farfield=False, fine=False, log=lambda _m: None)
    metrics = compute_metrics(result.freq_ghz, result.s11, wave.spec, engine="hfss")
    assert abs(metrics.f0_ghz - 2.471) / 2.471 * 100 <= 1.0


def test_symmetry_boundary_matches_full_model(tmp_path, clean_machine):
    """C4-T1: perfect-H symmetry on the feed axis keeps f0 and match."""
    base = _design()
    half = base.model_copy(update={"boundary": BoundaryRecipe(symmetry="perfect_h")})
    run_dir = tmp_path / "sym"
    result = HfssSolver(ANS_YS).run(half, run_dir, farfield=False, fine=False, log=lambda _m: None)
    metrics = compute_metrics(result.freq_ghz, result.s11, half.spec, engine="hfss")
    assert abs(metrics.f0_ghz - 2.471) / 2.471 * 100 <= 0.5
    assert abs(metrics.s11_at_f0_db - (-30.2)) <= 2.0


@pytest.mark.parametrize("boundary", ["febi", "pml"])
def test_alternate_boundaries_are_close_to_radiation(tmp_path, clean_machine, boundary):
    """C4-T2: PML and FE-BI keep the resonance within 0.5 % of the radiation boundary."""
    base = _design()
    other = base.model_copy(update={"boundary": BoundaryRecipe(type=boundary)})
    run_dir = tmp_path / boundary
    result = HfssSolver(ANS_YS).run(other, run_dir, farfield=False, fine=False, log=lambda _m: None)
    metrics = compute_metrics(result.freq_ghz, result.s11, other.spec, engine="hfss")
    assert abs(metrics.f0_ghz - 2.471) / 2.471 * 100 <= 0.5


def test_sweep_scale_moves_resonance(tmp_path, clean_machine):
    """C1-T2 (per-solve backend): f0 falls as the geometry scale grows."""
    from antenna_cli.design import save_design

    design = _design()
    path = tmp_path / "design.json"
    save_design(design, path)
    out = service.sweep(
        Store(tmp_path / "home"),
        path,
        var_specs=["acli_scale=0.96:1.04:3"],
        progress=lambda _m: None,
    )
    rows = [r for r in out["variations"] if r["state"] == "done"]
    assert len(rows) == 3
    f0 = [r["f0_ghz"] for r in rows]
    assert f0[0] > f0[1] > f0[2]


def test_gerber_round_trip_and_model_export(tmp_path, clean_machine):
    """C9-T1/T2: our fab export imports back exactly and the HFSS model exports."""
    from antenna_cli import service
    from antenna_cli.store import Store

    store = Store(tmp_path / "home")
    design = _design()
    design_path = tmp_path / "design.json"
    design_path.write_text(design.model_dump_json(), encoding="utf-8")
    submitted = service.sim_submit(store, design_path, wait=True, timeout=1800)
    job = submitted["job"]["id"]
    fab = service.export_fab_run(store, job, tmp_path / "fab", allow_failing=True)
    assert fab["files"]
    imported = service.import_gerber(tmp_path / "fab")
    assert imported["board_mm"] == list(design.board_mm)
    step = tmp_path / "model.step"
    out = service.export_model(store, job, step, "step")
    assert out["file"] == str(step) and step.is_file() and step.stat().st_size > 1000
