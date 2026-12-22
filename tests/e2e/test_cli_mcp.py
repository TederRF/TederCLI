"""CLI contract (exit codes, JSON) and MCP parity, for commands that need no solve.
Solving commands are exercised against real HFSS in tests/integration/test_hfss_pipeline.py."""

import asyncio
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from antenna_cli.cli import main

SILHOUETTE = Path(__file__).resolve().parents[1] / "golden" / "families" / "silhouette.png"


@pytest.fixture
def home(tmp_path):
    return str(tmp_path / "home")


def run(home, *args):
    r = CliRunner().invoke(main, ["--json", "--home", home, *args], catch_exceptions=False)
    lines = [ln for ln in r.output.strip().splitlines() if ln.startswith("{")]
    return r.exit_code, json.loads(lines[-1]) if lines else {}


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


def test_image_design_and_validate_without_solving(home, tmp_path):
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
        str(SILHOUETTE),
        "--role",
        "ground-cut",
        "--out",
        str(out),
    )
    assert code == 0 and data["family"] == "image-ground-cut" and data["drc_ok"]
    assert run(home, "design", "validate", str(out))[0] == 0
    code, data = run(home, "validate", str(out))
    assert code == 0 and {g["id"] for g in data["validation"]["gates"]} == {"input", "pre_solve"}


def test_image_trace_and_schema(home, tmp_path):
    code, data = run(home, "image", "trace", str(SILHOUETTE), "--out", str(tmp_path / "o.json"))
    assert code == 0 and (tmp_path / "o.preview.png").exists()
    code, data = run(home, "schema")
    assert {"Spec", "Design", "Metrics", "Verdict"} <= set(data)


def test_no_engine_option_remains(home):
    for cmd in (["sim", "submit", "--help"], ["tune", "--help"], ["create", "--help"]):
        r = CliRunner().invoke(main, cmd)
        assert "--engine" not in r.output and "fake" not in r.output.lower()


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


def test_mcp_tools_and_cli_parity(home):
    pytest.importorskip("mcp")
    from antenna_cli.mcp_server import build_server

    server = build_server(Path(home))
    tools, res = _call(server, "kb_show", {"kind": "substrates", "item_id": "fr4"})
    names = {t.name for t in tools.tools}
    assert {
        "doctor",
        "recommend",
        "explain",
        "design_new",
        "sim_submit",
        "sim_status",
        "runs_best",
        "create_start",
        "bench_start",
        "yield_start",
        "task_status",
        "export_fab",
        "hfss_sessions",
        "hfss_cleanup",
    } <= names
    for tool in tools.tools:  # the only solver is HFSS
        assert "engine" not in json.dumps(tool.input_schema.get("properties", {}))
    cleanup = next(t for t in tools.tools if t.name == "hfss_cleanup")
    assert "all" not in json.dumps(cleanup.input_schema.get("properties", {}))
    _, cli = run(home, "kb", "show", "substrates", "fr4")
    assert cli["schema_version"] == "2"
    cli_body = {
        k: v for k, v in cli.items() if k not in {"schema_version", "request_id", "duration_ms"}
    }
    assert _payload(res) == cli_body

    _, res = _call(server, "recommend", {"freq_ghz": 2.45, "size_w_mm": 40, "size_h_mm": 40})
    _, cli = run(home, "recommend", "--freq", "2.45", "--size", "40x40")
    assert _payload(res) == cli

    _, res = _call(server, "kb_show", {"kind": "substrates", "item_id": "nope"})
    _, cli = run(home, "kb", "show", "substrates", "nope")
    assert _payload(res) == cli and cli["error"]["exit_code"] == 5


def test_mcp_design_new(home, tmp_path):
    pytest.importorskip("mcp")
    from antenna_cli.mcp_server import build_server

    server = build_server(Path(home))
    d = tmp_path / "d.json"
    _, res = _call(
        server,
        "design_new",
        {"freq_ghz": 2.45, "out_path": str(d), "family": "slot", "substrate": "fr4"},
    )
    assert _payload(res)["ok"] and d.exists()
