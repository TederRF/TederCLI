"""Markdown design report. States plainly whether the numbers are simulated."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .schemas import Design, Metrics, RunManifest, ValidationReport, Verdict


def write_report(
    path: Path,
    summary: dict[str, Any],
    design: Design | None,
    verdict: Verdict | None,
    metrics: Metrics | None,
) -> None:
    tune = summary["tune"]
    lines = ["# Antenna design report", ""]
    if verdict is not None and not verdict.simulated:
        lines += [
            "> **NOT A SIMULATION RESULT.** These numbers came from the fake test engine.",
            "> Re-run with `--engine hfss` before relying on any value below.",
            "",
        ]
    result = "PASS" if tune["passed"] else "FAIL"
    lines += [f"**Result: {result}** ({tune['reason']}), {tune['iterations']} solve(s).", ""]
    if design is not None:
        s = design.spec
        lines += [
            "## Specification",
            f"- Target: {s.freq_ghz} GHz, bandwidth {s.bandwidth_mhz} MHz, S11 <= {s.s11_max_db} dB, "
            f"f0 within {s.f0_tol_pct} %.",
            f"- Size limit: {s.size_mm or 'none'} mm. Fabrication class: {s.fab_class.value}.",
            "",
            "## Design",
            f"- Family: `{design.family}`. Board: {design.board_mm[0]:.2f} x {design.board_mm[1]:.2f} mm.",
            f"- Substrate: {design.substrate.name} (er {design.substrate.er}, tan d {design.substrate.tand}, "
            f"h {design.substrate.h_mm} mm). Source: {design.substrate.source}.",
            f"- Tuned knobs: scale {design.params.get('scale', 1.0):.4f}, match {design.params.get('match', 1.0):.4f}.",
            "",
        ]
    rec = summary.get("recommendation")
    if rec:
        c = rec["chosen"]
        lines += [
            "## Why this antenna",
            f"Chosen: `{c['type']}` on `{c['substrate']}` (score {c['score']}).",
        ]
        lines += [f"- {r}" for r in c["reasons"]] + [""]
    if verdict is not None:
        lines += ["## Checks", "| check | passed | achieved | required |", "|---|---|---|---|"]
        lines += [
            f"| {c.name} | {'yes' if c.passed else '**no**'} | {c.achieved} | {c.required} |"
            for c in verdict.checks
        ]
        lines += [""]
        if verdict.suggestions:
            lines += ["## Notes and suggestions"] + [f"- {x}" for x in verdict.suggestions] + [""]
    if metrics is not None:
        lines += [
            "## Metrics",
            f"- f0 {metrics.f0_ghz:.4f} GHz, S11 at f0 {metrics.s11_at_f0_db:.2f} dB, "
            f"-10 dB bandwidth {metrics.bandwidth_mhz:.1f} MHz.",
            f"- Gain: {metrics.gain_dbi if metrics.gain_dbi is not None else 'not computed'}. "
            f"Mesh elements: {metrics.mesh_elements}.",
            "",
        ]
    mesh = summary["design"].get("mesh")
    if mesh:
        lines += [
            "## HFSS Student budget",
            f"- Estimated {mesh['volume_elements']} volume / {mesh['surface_elements']} surface elements "
            f"(caps {mesh['max_volume']} / {mesh['max_surface']}). The estimator is a heuristic.",
            *[f"- Change applied: {c}" for c in summary["design"].get("changes", [])],
            "",
        ]
    lines += [
        "## Limits of this report",
        "- Fabrication tolerance (er, thickness, etching) is not analyzed.",
        "- The connector is not modelled; expect some resonance shift on a real board.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_run_report(
    path: Path,
    run_dir: Path,
    validation: ValidationReport | None,
    manifest: RunManifest | None,
    verified: dict[str, Any] | None = None,
) -> None:
    """Standalone Markdown report for one run, including evidence level and artifact hashes."""
    lines = ["# Antenna run report", ""]
    if manifest:
        lines += [
            f"- Run: `{manifest.run_id}`  ",
            f"- Created: {manifest.created_utc}  ",
            f"- Tool: {manifest.tool.get('name')} {manifest.tool.get('version')}  ",
            f"- Engine: {manifest.engine.get('name')} "
            f"{manifest.engine.get('aedt_version') or ''} "
            f"(profile {manifest.engine.get('profile')})  ",
            f"- Design hash: `{manifest.design_hash}`",
            "",
        ]
    if validation is None:
        lines += ["## Validation", "", "No validation report was recorded for this run.", ""]
    else:
        evidence = "simulated" if validation.simulated else "analytic/fake (not simulated)"
        lines += [
            "## Validation",
            "",
            f"**Overall: {validation.overall.upper()}** — evidence: {evidence} "
            f"(`{validation.engine}`).",
            "",
            "| gate | status | check | measured | expected |",
            "|---|---|---|---|---|",
        ]
        for gate in validation.gates:
            lines.append(f"| {gate.id} | **{gate.status}** | | | |")
            for check in gate.checks:
                measured = check.measured if check.measured is not None else check.message or ""
                lines.append(
                    f"| | {check.status} | {check.id} | {measured} | {check.expected or ''} |"
                )
        if validation.warnings:
            lines += ["", "## Warnings"] + [f"- {w}" for w in validation.warnings]
        lines += [""]
    if verified is not None:
        lines += [
            "## Artifact integrity",
            "",
            f"{'PASS' if verified.get('ok') else 'FAIL'}: {len(manifest.artifacts) if manifest else 0} "
            f"artifacts checked.",
            "",
        ]
        for bad in verified.get("mismatches", []):
            lines.append(f"- {bad['path']}: {bad['problem']}")
    lines += [
        "## Files",
        "",
        "`design.json`, `s11.csv`, `results.s1p`, `metrics.json`, `verdict.json`, "
        "`validation.json`, `manifest.json` (where present).",
        "",
        "Simulation evidence supports engineering review; it is not certification.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
