"""Tests for the zero-license `antenna demo` bundle and additive `evidence_tier`."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from antenna_cli import service
from antenna_cli.cli import main
from antenna_cli.schemas import ValidationReport


def test_evidence_tier_defaults_to_none() -> None:
    report = ValidationReport(
        run_id="r1",
        overall="pass",
        gates=[],
        warnings=[],
        engine="hfss",
        simulated=True,
    )
    assert report.evidence_tier is None


def test_demo_bundle_is_unverified_and_offline(tmp_path: Path) -> None:
    out = tmp_path / "demo"
    res = service.demo(out)
    assert res["evidence_tier"] == "unverified"
    assert res["simulated"] is False
    assert (out / "design.json").is_file()
    assert (out / "validation.json").is_file()
    assert (out / "README.md").is_file()
    loaded = ValidationReport.model_validate_json((out / "validation.json").read_text("utf-8"))
    assert loaded.evidence_tier == "unverified"


def test_cli_demo_command_json(tmp_path: Path) -> None:
    out = tmp_path / "cli-demo"
    result = CliRunner().invoke(main, ["--json", "demo", "--out", str(out)])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output.strip().splitlines()[-1])
    assert payload["ok"] is True
    assert payload["evidence_tier"] == "unverified"
    assert (out / "design.json").is_file()
