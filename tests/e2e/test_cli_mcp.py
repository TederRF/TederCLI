"""CLI contract (exit codes, JSON) and MCP parity."""

import asyncio
import json

import pytest
from click.testing import CliRunner
from PIL import Image, ImageDraw

from antenna_cli.cli import main

mcp = pytest.importorskip("mcp")


@pytest.fixture
def home(tmp_path):
    return str(tmp_path / "home")


def run(home, *args):
    r = CliRunner().invoke(main, ["--json", "--home", home, *args], catch_exceptions=False)
    lines = [ln for ln in r.output.strip().splitlines() if ln.startswith("{")]
    return r.exit_code, json.loads(lines[-1]) if lines else {}


@pytest.fixture
def image(tmp_path):
    img = Image.new("RGB", (200, 200), "white")
    d = ImageDraw.Draw(img)
    d.ellipse((50, 10, 150, 110), fill="black")
    d.rectangle((85, 100, 115, 190), fill="black")
    p = tmp_path / "logo.png"
    img.save(p)
    return p


def test_exit_codes(home, tmp_path):
    assert run(home, "kb", "show", "substrates", "fr4")[0] == 0
    assert run(home, "kb", "show", "substrates", "nope")[0] == 5
    code, data = run(home, "recommend", "--size", "40x40")
    assert code == 2 and data["error"]["subcode"] == "MISSING_FREQ"
    assert run(home, "recommend", "--freq", "-1")[0] == 2
    assert run(home, "sim", "status", "nope")[0] == 5
    code, data = run(
        home,
        "design",
        "new",
        "--freq",
        "2.45",
        "--size",
        "10x10",
        "--family",
        "patch-rect",
        "--out",
        str(tmp_path / "d.json"),
    )
    assert code == 2 and data["error"]["details"]["rejections"]


def test_full_pipeline_through_the_cli(home, tmp_path, image):
    out = tmp_path / "design.json"
    code, data = run(
        home,
        "design",
        "new",
        "--freq",
        "2.45",
        "--size",
        "60x60",
        "--substrate",
        "fr4",
        "--image",
        str(image),
        "--out",
        str(out),
    )
    assert code == 0 and data["family"] == "image-radiator" and data["drc_ok"]
    assert run(home, "design", "validate", str(out))[0] == 0
    code, data = run(home, "sim", "submit", str(out), "--engine", "fake", "--wait")
    assert code == 0 and data["job"]["state"] == "done"
    job = data["job"]["id"]
    code, res = run(home, "sim", "results", job)
    assert res["verdict"]["simulated"] is False
    code, _ = run(home, "export", "fab", job, "--out", str(tmp_path / "fab"))
    assert code == 2
    code, data = run(home, "tune", str(out), "--engine", "fake")
    assert code == 0 and data["result"]["passed"]
    code, data = run(home, "tune", str(out), "--engine", "fake", "--max-iter", "1")
    assert code == 7 and not data["result"]["passed"]


def test_create_one_shot(home, tmp_path, image):
    out = tmp_path / "create"
    code, data = run(
        home,
        "create",
        "--image",
        str(image),
        "--freq",
        "2.45",
        "--size",
        "60x60",
        "--substrate",
        "fr4",
        "--engine",
        "fake",
        "--out",
        str(out),
        "--export-fab",
        "--allow-unsimulated",
    )
    assert code == 0 and data["tune"]["passed"]
    report = (out / "REPORT.md").read_text()
    assert "NOT A SIMULATION RESULT" in report and "PASS" in report
    assert (out / "fab" / "manifest.json").exists()
    assert (out / "design_final.png").exists()


def test_image_trace_and_schema(home, tmp_path, image):
    code, data = run(home, "image", "trace", str(image), "--out", str(tmp_path / "o.json"))
    assert code == 0 and (tmp_path / "o.preview.png").exists()
    code, data = run(home, "schema")
    assert {"Spec", "Design", "Metrics", "Verdict"} <= set(data)


def test_hfss_cleanup_is_a_dry_run_without_yes(home, monkeypatch):
    import antenna_cli.doctor as doc

    monkeypatch.setattr(doc, "aedt_processes", lambda: [{"name": "ansysedtsv.exe", "pid": 1}])
    code, data = run(home, "hfss", "cleanup")
    assert code == 0 and data["dry_run"] is True and data["stopped"] == []


def _call(server, name, args):
    from mcp.client import Client

    async def go():
        async with Client(server) as c:
            tools = await c.list_tools()
            res = await c.call_tool(name, args)
            return tools, res

    return asyncio.run(go())


def _payload(res):
    if getattr(res, "structured_content", None):
        sc = res.structured_content
        return sc.get("result", sc)
    return json.loads(res.content[0].text)


def test_mcp_tools_and_cli_parity(home, tmp_path):
    from pathlib import Path

    from antenna_cli.mcp_server import build_server

    server = build_server(Path(home))
    tools, res = _call(server, "kb_show", {"kind": "substrates", "item_id": "fr4"})
    names = {t.name for t in tools.tools}
    assert {
        "doctor",
        "recommend",
        "design_new",
        "sim_submit",
        "sim_status",
        "runs_best",
        "create_start",
        "task_status",
        "export_fab",
        "hfss_sessions",
        "hfss_cleanup",
    } <= names
    # MCP cleanup can never target sessions this tool did not start.
    cleanup = next(t for t in tools.tools if t.name == "hfss_cleanup")
    assert "all" not in json.dumps(cleanup.input_schema.get("properties", {}))
    _, cli = run(home, "kb", "show", "substrates", "fr4")
    assert _payload(res) == cli

    _, res = _call(server, "recommend", {"freq_ghz": 2.45, "size_w_mm": 40, "size_h_mm": 40})
    _, cli = run(home, "recommend", "--freq", "2.45", "--size", "40x40")
    assert _payload(res) == cli

    _, res = _call(server, "kb_show", {"kind": "substrates", "item_id": "nope"})
    _, cli = run(home, "kb", "show", "substrates", "nope")
    assert _payload(res) == cli and cli["error"]["exit_code"] == 5


def test_mcp_design_and_submit(home, tmp_path):
    from pathlib import Path

    from antenna_cli.mcp_server import build_server

    server = build_server(Path(home))
    d = tmp_path / "d.json"
    _, res = _call(
        server,
        "design_new",
        {"freq_ghz": 2.45, "out_path": str(d), "family": "slot", "substrate": "fr4"},
    )
    assert _payload(res)["ok"] and d.exists()
    _, res = _call(server, "sim_submit", {"design_path": str(d), "engine": "fake"})
    job = _payload(res)["job"]["id"]
    from antenna_cli.jobs import wait_for_job
    from antenna_cli.store import Store

    wait_for_job(Store(Path(home)), job, timeout=120)
    _, res = _call(server, "sim_results", {"job_id": job})
    assert _payload(res)["verdict"]["simulated"] is False
