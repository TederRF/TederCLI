"""Capability probe: which licensed HFSS features this AEDT install allows.

Optimetrics, FE-BI, PML, Floquet ports, SBR+ and SAR depend on the licence and the AEDT
release. Each probe is one PyAEDT call on a scratch project, with no solve. Results are
cached in `$ANTENNA_HOME/capabilities.json` per AEDT version and profile, so a command can
refuse a missing feature before launching a solve.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..errors import AntennaError, ExitCode
from ..profile import SolverProfile

CACHE_FILE = "capabilities.json"
#: feature -> one-line description shown to users
FEATURES: dict[str, str] = {
    "optimetrics_parametric": "Optimetrics parametric sweep",
    "optimetrics_optimization": "Optimetrics optimization",
    "febi": "FE-BI hybrid boundary",
    "pml": "PML boundary",
    "floquet_port": "Floquet port (unit cells)",
    "sbr_plus": "SBR+ installed-performance solver",
    "sar": "SAR setup",
}
Probe = Callable[[Any, Path], "tuple[str, str]"]


def _new_design(hfss: Any, name: str) -> None:
    """A clean design per probe so names and setups cannot collide."""
    hfss.insert_design(name)


def _box(hfss: Any, name: str = "acli_probe") -> Any:
    return hfss.modeler.create_box([0, 0, 0], [10, 10, 1], name=name, material="air")


def _optimetrics_parametric(hfss: Any, work: Path) -> tuple[str, str]:
    _new_design(hfss, "probe_optimetrics")
    setup = hfss.create_setup("probe_setup")
    setup.props["Frequency"] = "2.45GHz"
    setup.update()
    params = hfss.parametrics
    params.add(
        "probe_var",
        start_point=1.0,
        end_point=1.1,
        variation_type="LinearStep",
        step=0.1,
        solution="probe_setup : LastAdaptive",
    )
    return "available", "Optimetrics parametric setup created"


def _optimetrics_optimization(hfss: Any, work: Path) -> tuple[str, str]:
    _new_design(hfss, "probe_optimization")
    setup = hfss.create_setup("probe_setup")
    setup.props["Frequency"] = "2.45GHz"
    setup.update()
    hfss.optimizations.add(
        calculation="S(1,1)", ranges={"Freq": ["2.4GHz", "2.5GHz"]}, solution=setup.name
    )
    return "available", "Optimetrics optimization created"


def _febi(hfss: Any, work: Path) -> tuple[str, str]:
    _new_design(hfss, "probe_febi")
    box = _box(hfss)
    hfss.assign_febi(box.name)
    return "available", "FE-BI boundary assigned"


def _pml(hfss: Any, work: Path) -> tuple[str, str]:
    _new_design(hfss, "probe_pml")
    hfss.create_open_region("2.45GHz", "PML")
    return "available", "PML region created"


def _floquet(hfss: Any, work: Path) -> tuple[str, str]:
    _new_design(hfss, "probe_floquet")
    box = _box(hfss)
    hfss.assign_lattice_pair([box.faces[0].id, box.faces[1].id])
    hfss.create_floquet_port(box.faces[2], modes=1)
    return "available", "Floquet port created"


def _sbr_plus(hfss: Any, work: Path) -> tuple[str, str]:
    hfss.create_sbr_antenna()
    return "available", "SBR+ antenna created"


def _sar(hfss: Any, work: Path) -> tuple[str, str]:
    _new_design(hfss, "probe_sar")
    hfss.create_setup("probe_setup")
    hfss.sar_setup()
    return "available", "SAR setup created"


PROBES: dict[str, Probe] = {
    "optimetrics_parametric": _optimetrics_parametric,
    "optimetrics_optimization": _optimetrics_optimization,
    "febi": _febi,
    "pml": _pml,
    "floquet_port": _floquet,
    "sbr_plus": _sbr_plus,
    "sar": _sar,
}


def cache_key(profile: SolverProfile) -> str:
    return f"{profile.name}:{profile.version}"


def load_cache(home: Path) -> dict[str, Any]:
    path = home / CACHE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def cached(home: Path, profile: SolverProfile) -> dict[str, Any] | None:
    entry = load_cache(home).get(cache_key(profile))
    return entry if isinstance(entry, dict) else None


def store_cache(home: Path, profile: SolverProfile, report: dict[str, Any]) -> Path:
    home.mkdir(parents=True, exist_ok=True)
    data = load_cache(home)
    data[cache_key(profile)] = report
    path = home / CACHE_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def probe_all(hfss: Any, work: Path, *, log: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Run every probe on an open HFSS session. Each failure is an AEDT refusal, not a crash."""
    say = log or (lambda _m: None)
    work.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, probe in PROBES.items():
        try:
            state, message = probe(hfss, work)
        except Exception as exc:  # noqa: BLE001 - an AEDT refusal is data, not a crash
            state, message = "not_available", f"{type(exc).__name__}: {exc}"[:500]
        entries.append({"feature": name, "state": state, "detail": message})
        say(f"{name}: {state}")
    return {"features": entries, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def probe_now(
    home: Path, profile: SolverProfile, *, log: Callable[[str], None] | None = None
) -> dict[str, Any]:
    """Open one AEDT scratch session, probe everything, close it and cache the report."""
    import tempfile

    from .hfss import HfssSolver

    solver = HfssSolver(profile)
    work = Path(tempfile.mkdtemp(prefix="acli_caps_"))
    app = solver.open(work / "capabilities.aedt", work)
    try:
        report = probe_all(app, work, log=log)
    finally:
        app.release_desktop(close_projects=True, close_desktop=True)
    report["profile"] = profile.name
    report["aedt_version"] = profile.version
    report["cache"] = str(store_cache(home, profile, report))
    return report


def status(home: Path, profile: SolverProfile, feature: str) -> str | None:
    """Cached state of one feature, or None when no probe has run."""
    entry = cached(home, profile)
    if not entry:
        return None
    for row in entry.get("features", []):
        if row.get("feature") == feature:
            return str(row.get("state"))
    return None


def require(
    home: Path, profile: SolverProfile, feature: str, *, run_probe: Callable[[], dict[str, Any]]
) -> str:
    """Return the feature state; run `run_probe` once if the cache is empty.

    Raises FEATURE_NOT_LICENSED for a feature the licence or AEDT release does not provide.
    """
    if feature not in FEATURES:
        raise ValueError(f"unknown capability {feature!r}")
    state = status(home, profile, feature)
    if state is None:
        run_probe()
        state = status(home, profile, feature)
    if state != "available":
        detail = ""
        entry = cached(home, profile) or {}
        for row in entry.get("features", []):
            if row.get("feature") == feature:
                detail = str(row.get("detail", ""))
        raise AntennaError(
            f"{FEATURES[feature]} is not available on {profile.label} {profile.version}: {detail}",
            code=ExitCode.SOLVER_ERROR,
            subcode="FEATURE_NOT_LICENSED",
            details={
                "feature": feature,
                "state": state or "unknown",
                "aedt_version": profile.version,
            },
        )
    return state
