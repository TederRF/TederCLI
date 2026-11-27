"""Real HFSS Student solves. Run only on a machine with HFSS Student: `pytest --run-hfss`.

Preconditions (AGENTS.md): no AEDT session running, gRPC port free. The test refuses to
start otherwise instead of stopping someone's session.
"""

import json

import pytest
from click.testing import CliRunner

from antenna_cli.cli import main
from antenna_cli.engine.aedt_session import discover_sessions

pytestmark = pytest.mark.hfss


def cli(home, *args):
    r = CliRunner().invoke(main, ["--json", "--home", str(home), *args], catch_exceptions=False)
    lines = [ln for ln in r.output.strip().splitlines() if ln.startswith("{")]
    return r.exit_code, json.loads(lines[-1]) if lines else {}


@pytest.fixture
def clean_machine():
    if discover_sessions():
        pytest.skip("an AEDT session is already running; close it first (HFSS Student allows one)")
    yield
    assert discover_sessions() == [], "the solve left an AEDT session running"


def test_real_patch_solve_through_the_cli(tmp_path, clean_machine):
    home, design = tmp_path / "home", tmp_path / "patch.json"
    code, _ = cli(
        home,
        "design",
        "new",
        "--freq",
        "2.45",
        "--family",
        "patch-rect",
        "--substrate",
        "fr4",
        "--out",
        str(design),
    )
    assert code == 0
    code, data = cli(
        home, "sim", "submit", str(design), "--engine", "hfss", "--wait", "--timeout", "1800"
    )
    assert code == 0 and data["job"]["state"] == "done", data
    job = data["job"]["id"]
    code, res = cli(home, "sim", "results", job)
    v, m = res["verdict"], res["metrics"]
    assert v["simulated"] is True and v["engine"] == "hfss"
    assert 1.9 < m["f0_ghz"] < 3.0  # analytic inset patch on FR-4 lands near the target
    assert m["mesh_elements"] and m["mesh_elements"] < 64_000
    assert m["converged_delta_s"] is not None and m["converged_delta_s"] <= 0.03
    files = set(res["files"])
    assert {
        "results.s1p",
        "hfss_native.s1p",
        "messages.json",
        "aedt_session.json",
        "validation.txt",
    } <= files
