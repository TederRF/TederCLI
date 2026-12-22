"""Per-family real-HFSS golden suite. Opt in with `pytest --run-hfss`.

Run a single family with ANTENNA_GOLDEN_FAMILY=patch-rect. On a self-hosted Windows runner
the same command runs from `.github/workflows/hfss.yml`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from antenna_cli import service
from antenna_cli.engine.aedt_session import discover_sessions
from antenna_cli.store import Store

pytestmark = pytest.mark.hfss


@pytest.fixture(scope="module", autouse=True)
def clean_machine():
    if discover_sessions():
        pytest.skip("an AEDT session is already running; close it first")
    yield
    assert discover_sessions() == [], "the suite left an AEDT session running"


GOLDEN_DIR = Path(__file__).resolve().parents[1] / "golden" / "families"


def _goldens() -> list[dict]:
    if not GOLDEN_DIR.is_dir():
        return []
    only = os.environ.get("ANTENNA_GOLDEN_FAMILY")
    out = []
    for path in sorted(GOLDEN_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if only and data["family"] != only:
            continue
        out.append(data)
    return out


@pytest.mark.parametrize("golden", _goldens(), ids=lambda g: g["family"])
def test_family_matches_its_real_hfss_golden(golden, tmp_path):
    store = Store(tmp_path / "home")
    spec = dict(golden["spec"])
    family = golden["family"]
    image = GOLDEN_DIR / golden["image"] if golden.get("image") else None
    summary = service.create(
        store,
        spec,
        image=image,
        engine="hfss",
        out=tmp_path / "out",
        family=family,
        max_iter=8,
        wall_time_s=3600,
    )
    tune = summary["tune"]
    assert tune["passed"], f"{family}: {tune['reason']}"
    metrics = tune["metrics"]
    expected = golden["metrics"]
    tol = golden["tolerances"]
    assert abs(metrics["f0_ghz"] - expected["f0_ghz"]) / expected["f0_ghz"] * 100 <= tol["f0_pct"]
    assert abs(metrics["s11_at_f0_db"] - expected["s11_at_f0_db"]) <= tol["s11_db"]
    if expected["bandwidth_mhz"]:
        delta = abs(metrics["bandwidth_mhz"] - expected["bandwidth_mhz"])
        assert delta / expected["bandwidth_mhz"] * 100 <= tol["bandwidth_pct"]
    if expected.get("mesh_elements") and metrics.get("mesh_elements"):
        delta = abs(metrics["mesh_elements"] - expected["mesh_elements"])
        assert delta / expected["mesh_elements"] * 100 <= tol["mesh_pct"]
