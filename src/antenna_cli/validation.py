"""Validation gates 0 to 4 and the evidence report.

The report answers a different question from `verdict.json`: not only "does this meet the
spec?", but "how much evidence supports that claim?". A check is `pass`, `fail`, `warn`,
`not_run` or `skipped`; `not_run` is never silently promoted to `pass`.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import numpy as np

from . import kb
from .analysis.metrics import MAX_DELTA_S_COARSE, MAX_DELTA_S_FINE
from .drc import check_design
from .errors import AntennaError
from .mesh import estimate_mesh
from .profile import SolverProfile
from .schemas import (
    Design,
    GateCheck,
    Metrics,
    ValidationGate,
    ValidationReport,
    ValidationStatus,
    Verdict,
)

REQUIRED_GATES = ("input", "pre_solve", "solve_quality", "result")


def _check(
    cid: str,
    status: ValidationStatus,
    measured: Any = None,
    expected: str | None = None,
    *,
    units: str | None = None,
    source: str | None = None,
    evidence: Iterable[str] = (),
    message: str | None = None,
) -> GateCheck:
    return GateCheck(
        id=cid,
        status=status,
        measured=measured,
        expected=expected,
        units=units,
        source=source,
        evidence=list(evidence),
        message=message,
    )


def _gate(gid: str, checks: list[GateCheck]) -> ValidationGate:
    statuses = [c.status for c in checks if c.status != "skipped"]
    status: ValidationStatus
    if not statuses:
        status = "not_run"
    elif "fail" in statuses:
        status = "fail"
    elif "warn" in statuses:
        status = "warn"
    elif "not_run" in statuses:
        status = "not_run"
    else:
        status = "pass"
    return ValidationGate(id=gid, status=status, checks=checks)


def physics_checks(
    freq_ghz: np.ndarray,
    s11: np.ndarray,
    metrics: Metrics,
    *,
    farfield: bool,
) -> list[GateCheck]:
    """Numerical sanity: finite, increasing grid, passive S11, physical efficiency/gain."""
    out: list[GateCheck] = []
    f = np.asarray(freq_ghz, dtype=float)
    s = np.asarray(s11)
    finite = (
        f.ndim == 1
        and s.shape == f.shape
        and f.size >= 3
        and bool(np.all(np.isfinite(f)))
        and bool(np.all(np.isfinite(s)))
    )
    out.append(
        _check(
            "finite_sparams",
            "pass" if finite else "fail",
            {"points": int(f.size)},
            "all samples finite",
            source="s11.csv",
            message=None if finite else "NaN or Inf in the exported S-parameters",
        )
    )
    increasing = finite and bool(np.all(np.diff(f) > 0))
    out.append(
        _check(
            "frequency_grid",
            "pass" if increasing else "fail",
            "strictly increasing" if increasing else "not increasing",
            "strictly increasing",
            source="s11.csv",
        )
    )
    if finite:
        peak = float(np.max(np.abs(s)))
        status: ValidationStatus
        if peak <= 1.001:
            status, msg = "pass", None
        elif peak <= 1.05:
            status, msg = "warn", "|S11| slightly above 1: numerical noise or a bad export"
        else:
            status, msg = "fail", "|S11| above 1: the result is not passive"
        out.append(
            _check(
                "passive_s11",
                status,
                round(peak, 5),
                "<= 1",
                source="s11.csv",
                message=msg,
            )
        )
    else:
        out.append(_check("passive_s11", "not_run", source="s11.csv"))
    if not farfield:
        out.append(_check("efficiency_bounds", "skipped", message="no far-field solve requested"))
        out.append(_check("gain_directivity", "skipped", message="no far-field solve requested"))
        return out
    eff = metrics.efficiency
    if eff is None:
        out.append(_check("efficiency_bounds", "not_run", message="efficiency not exported"))
    else:
        out.append(
            _check(
                "efficiency_bounds",
                "pass" if 0.0 <= eff <= 1.0 else "fail",
                round(eff, 5),
                "0 <= efficiency <= 1",
                source="far-field export",
            )
        )
    directivity_dbi = metrics.directivity_dbi
    realized_dbi = metrics.realized_gain_dbi
    if directivity_dbi is not None and realized_dbi is not None:
        gain_dbi = metrics.gain_dbi
        ordered = realized_dbi <= (gain_dbi if gain_dbi is not None else realized_dbi) + 0.2
        gain_le_directivity = gain_dbi is None or gain_dbi <= directivity_dbi + 0.2
        ok = ordered and gain_le_directivity
        out.append(
            _check(
                "gain_order",
                "pass" if ok else "fail",
                {
                    "realized_gain_dbi": round(realized_dbi, 3),
                    "gain_dbi": None if gain_dbi is None else round(gain_dbi, 3),
                    "directivity_dbi": round(directivity_dbi, 3),
                },
                "realized gain <= gain <= directivity",
                source="far-field export",
            )
        )
    gain = metrics.gain_dbi
    if gain is None or eff is None or eff <= 0:
        out.append(_check("gain_directivity", "not_run", message="gain/directivity unavailable"))
    else:
        # Realized gain G = D * radiation efficiency (linear), so D_dBi = G_dBi - 10log10(eff).
        directivity = float(gain - 10.0 * np.log10(eff))
        ok = np.isfinite(directivity) and directivity >= gain - 0.5
        out.append(
            _check(
                "gain_directivity",
                "pass" if ok else "fail",
                {"realized_gain_dbi": round(gain, 3), "directivity_dbi": round(directivity, 3)},
                "directivity >= realized gain - 0.5 dB",
                units="dBi",
                source="far-field export",
            )
        )
    return out


def input_gate(design: Design) -> ValidationGate:
    checks = [
        _check(
            "spec_schema",
            "pass",
            design.spec.freq_ghz,
            "valid Spec",
            units="GHz",
            source="design.json",
        ),
        _check(
            "board",
            "pass" if all(v > 0 for v in design.board_mm) else "fail",
            list(design.board_mm),
            "> 0",
            units="mm",
            source="design.json",
        ),
    ]
    try:
        sub = kb.get_substrate(design.substrate.id)
        checks.append(
            _check(
                "substrate_verified",
                "pass" if sub.verified else "warn",
                sub.verified,
                "verified substrate data",
                source=sub.source,
                message=None if sub.verified else sub.notes,
            )
        )
    except AntennaError:
        checks.append(
            _check(
                "substrate_verified",
                "warn",
                design.substrate.id,
                "substrate in the knowledge base",
                message="custom substrate: use the datasheet and verify it",
            )
        )
    lookup_type = design.family if design.spec.type == "auto" else design.spec.type
    try:
        entry = kb.get_type(lookup_type)
        mapped = entry.family == design.family
        checks.append(
            _check(
                "type_verified",
                "pass" if mapped else "warn",
                entry.id,
                f"family mapping {design.family!r}",
                source=entry.source,
                message=None if mapped else "type is not mapped to this family",
            )
        )
    except AntennaError:
        checks.append(
            _check(
                "type_verified",
                "warn",
                lookup_type,
                "type in the knowledge base",
                message="plugin/custom type: no knowledge-base entry",
            )
        )
    return _gate("input", checks)


def pre_solve_gate(design: Design, profile: SolverProfile) -> ValidationGate:
    drc = check_design(design)
    est = estimate_mesh(design, profile)
    checks = [
        _check(
            "drc",
            "pass" if drc["ok"] else "fail",
            drc["violations"],
            "no violations",
            source="drc",
            evidence=["design.json"],
        ),
        _check(
            "mesh_budget",
            "pass" if est.within_budget else "fail",
            {"estimated_volume": est.volume_elements, "estimated_surface": est.surface_elements},
            f"<= {est.max_volume} volume / {est.max_surface} surface",
            source=f"profile:{profile.name}",
            message=None if est.within_budget else "mesh budget exceeded before solving",
        ),
    ]
    return _gate("pre_solve", checks)


def solve_quality_gate(
    metrics: Metrics,
    *,
    simulated: bool,
    fine: bool,
    farfield: bool,
    freq_ghz: np.ndarray,
    s11: np.ndarray,
) -> ValidationGate:
    checks: list[GateCheck] = []
    if not simulated:
        checks.append(
            _check(
                "simulation",
                "not_run",
                message="not an HFSS solve: this run is not electromagnetic evidence",
            )
        )
    else:
        target = MAX_DELTA_S_FINE if fine else MAX_DELTA_S_COARSE
        delta = metrics.converged_delta_s
        checks.append(
            _check(
                "convergence",
                "not_run" if delta is None else ("pass" if delta <= target else "fail"),
                delta,
                f"<= {target}",
                source="convergence.conv",
                evidence=["convergence.conv"],
            )
        )
        checks.append(
            _check(
                "mesh",
                "not_run" if metrics.mesh_elements is None else "pass",
                metrics.mesh_elements,
                "reported by solver",
                units="elements",
                source="mesh_stats.mstat",
                evidence=["mesh_stats.mstat"],
            )
        )
    checks.extend(physics_checks(freq_ghz, s11, metrics, farfield=farfield))
    return _gate("solve_quality", checks)


def result_gate(verdict: Verdict) -> ValidationGate:
    checks = [
        _check(
            c.name,
            "pass" if c.passed else "fail",
            c.achieved,
            c.required,
            source="spec",
            evidence=["verdict.json", "metrics.json"],
        )
        for c in verdict.checks
    ]
    return _gate("result", checks)


def tolerance_check(tolerance: dict[str, Any] | None) -> GateCheck:
    """Gate-4 tolerance/yield check from a `tolerance_yield.json` summary (or not run)."""
    if not tolerance:
        return _check(
            "tolerance_yield",
            "not_run",
            message="no tolerance/yield study: run `antenna yield --run <run>`",
        )
    value = tolerance.get("yield")
    min_yield = float(tolerance.get("min_yield", 0.9))
    expected = f">= {min_yield:.0%} of samples meet the spec"
    if value is None:
        return _check(
            "tolerance_yield",
            "not_run",
            "no completed samples",
            expected,
            source="tolerance_yield.json",
            message="every tolerance sample failed to solve",
        )
    simulated = bool(tolerance.get("simulated"))
    status: ValidationStatus = "pass" if simulated and value >= min_yield else "warn"
    f0 = tolerance.get("f0_ghz") or {}
    message = (
        f"yield {value:.0%} over {tolerance.get('samples_completed')} samples; "
        f"f0 P5-P95 {f0.get('p5')}-{f0.get('p95')} GHz"
    )
    if not simulated:
        message += " (test-double engine: not evidence)"
    return _check(
        "tolerance_yield",
        status,
        round(float(value), 4),
        expected,
        source="tolerance_yield.json",
        evidence=["tolerance_yield.json"],
        message=message,
    )


def robustness_gate(
    *,
    simulated: bool,
    fine: bool,
    measured: bool = False,
    tolerance: dict[str, Any] | None = None,
) -> ValidationGate:
    checks = [
        _check(
            "fine_mesh_repeat",
            "pass" if simulated and fine else "not_run",
            "done" if simulated and fine else "not requested",
            "fine-mesh verification",
            source="options.json",
        ),
        tolerance_check(tolerance),
        _check(
            "measured_comparison",
            "pass" if measured else "not_run",
            "compared" if measured else "no measured data",
            "simulated-vs-measured comparison",
            source="measured touchstone",
        ),
    ]
    return _gate("robustness", checks)


def build_report(
    *,
    run_id: str,
    design: Design,
    metrics: Metrics,
    verdict: Verdict,
    freq_ghz: np.ndarray,
    s11: np.ndarray,
    profile: SolverProfile,
    fine: bool = False,
    farfield: bool = False,
    measured: bool = False,
    tolerance: dict[str, Any] | None = None,
) -> ValidationReport:
    gates = [
        input_gate(design),
        pre_solve_gate(design, profile),
        solve_quality_gate(
            metrics,
            simulated=verdict.simulated,
            fine=fine,
            farfield=farfield,
            freq_ghz=freq_ghz,
            s11=s11,
        ),
        result_gate(verdict),
        robustness_gate(
            simulated=verdict.simulated, fine=fine, measured=measured, tolerance=tolerance
        ),
    ]
    sq_pass = gates[2].status in ("pass", "warn")
    if measured:
        tier = "vna_measured"
    elif verdict.simulated and metrics.engine == "hfss":
        tier = "hfss_verified" if (fine and sq_pass) else "hfss_coarse"
    elif verdict.simulated:
        tier = "open_em"
    else:
        tier = "unverified"
    return ValidationReport(
        run_id=run_id,
        overall=_overall(gates),
        gates=gates,
        warnings=_warnings(gates),
        engine=metrics.engine,
        simulated=verdict.simulated,
        evidence_tier=tier,
    )


def _overall(gates: list[ValidationGate]) -> ValidationStatus:
    by_id = {g.id: g for g in gates}
    required = [by_id[g] for g in REQUIRED_GATES if g in by_id]
    if any(g.status == "fail" for g in required):
        return "fail"
    if any(g.status == "not_run" for g in required):
        return "not_run"
    if any(g.status == "warn" for g in gates):
        return "warn"
    return "pass"


def _warnings(gates: list[ValidationGate]) -> list[str]:
    return [c.message for g in gates for c in g.checks if c.status == "warn" and c.message]


def apply_tolerance(report: ValidationReport, tolerance: dict[str, Any]) -> ValidationReport:
    """The same report with its tolerance_yield check replaced by a study result."""
    gates = []
    for g in report.gates:
        if g.id == "robustness":
            checks = [
                tolerance_check(tolerance) if c.id == "tolerance_yield" else c for c in g.checks
            ]
            g = _gate("robustness", checks)
        gates.append(g)
    return report.model_copy(
        update={"gates": gates, "overall": _overall(gates), "warnings": _warnings(gates)}
    )


def write_report(run_dir: Path, report: ValidationReport) -> None:
    (run_dir / "validation.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")


def read_report(run_dir: Path) -> ValidationReport | None:
    path = run_dir / "validation.json"
    if not path.is_file():
        return None
    try:
        return ValidationReport.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def design_report(design: Design, profile: SolverProfile) -> ValidationReport:
    """Pre-solve-only report for `antenna validate <design.json>`."""
    gates = [input_gate(design), pre_solve_gate(design, profile)]
    overall: ValidationStatus = (
        "fail"
        if any(g.status == "fail" for g in gates)
        else ("warn" if any(g.status == "warn" for g in gates) else "pass")
    )
    return ValidationReport(
        run_id=design.name,
        overall=overall,
        gates=gates,
        warnings=[c.message for g in gates for c in g.checks if c.status == "warn" and c.message],
        engine="pre-solve",
        simulated=False,
        evidence_tier="unverified",
    )
