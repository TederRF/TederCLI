"""GUI form model: validated values, no Tk imports, so it is testable headless."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..families import families
from ..schemas import Spec


@dataclass
class FormState:
    freq_ghz: float = 2.45
    bandwidth_mhz: float = 100.0
    width_mm: float = 50.0
    height_mm: float = 50.0
    substrate: str = "fr4"
    family: str = "auto"
    engine: str = "hfss"
    f0_tol_pct: float = 1.0
    farfield: bool = False

    def to_spec(self) -> Spec:
        return Spec(
            freq_ghz=self.freq_ghz,
            bandwidth_mhz=self.bandwidth_mhz,
            size_mm=(self.width_mm, self.height_mm),
            substrate=None if self.substrate == "auto" else self.substrate,
            type="auto" if self.family == "auto" else self.family,
            f0_tol_pct=self.f0_tol_pct,
        )


def supported_family_ids() -> list[str]:
    return sorted(fid for fid, fam in families().items() if fam.supported)


def substrate_ids() -> list[str]:
    from .. import kb

    return sorted(kb.substrates())


def format_validation(report: dict[str, Any]) -> str:
    """Compact text summary of a validation report for the detail pane."""
    lines = [
        f"Overall: {report.get('overall', '?').upper()} "
        f"({report.get('engine', '?')}, simulated={report.get('simulated')})"
    ]
    for gate in report.get("gates", []):
        lines.append(f"[{gate['status'].upper():7s}] {gate['id']}")
        for check in gate.get("checks", []):
            measured = check.get("measured")
            if measured is None:
                measured = check.get("message") or ""
            lines.append(
                f"    {check['id']}: {check['status']}  {measured}  {check.get('expected') or ''}"
            )
    return "\n".join(lines)
