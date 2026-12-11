"""AEDT session discovery, ownership and diagnostics.

Portions of this module are adapted from PyAEDT-MCP
(https://github.com/ansys/pyaedt-mcp, src/ansys/aedt/mcp/helpers.py and lanes/registry.py),
Copyright (C) 2026 Synopsys, Inc. and ANSYS, Inc., licensed under the Apache License 2.0.
Changes: Student-only defaults, ownership tracking per job, typed records, error
classification for HFSS Student, and no dependency on PyAEDT's CLI (it needs `typer`).
See THIRD_PARTY_NOTICES.md.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

AEDT_PROCESS_NAMES = {
    "ansysedt.exe": False,
    "ansysedt": False,
    "ansysedtsv.exe": True,
    "ansysedtsv": True,
}
SESSION_FILE = "aedt_session.json"
MESSAGE_SEVERITIES = {0: "info", 1: "warning", 2: "error", 3: "fatal"}

# Text signatures -> stable sub-codes. Order matters: first match wins.
_SIGNATURES: list[tuple[str, re.Pattern[str]]] = [
    (
        "STUDENT_MESH_LIMIT",
        re.compile(r"(mesh|element|tetrahedr).{0,80}(limit|exceed|maximum|student)", re.I | re.S),
    ),
    (
        "STUDENT_LICENSE",
        re.compile(
            r"flexnet|-5,?357|no such feature exists|hfss_gui|licen[cs]e (error|checkout|not available)",
            re.I,
        ),
    ),
    (
        "AEDT_CONNECTION_BROKEN",
        re.compile(
            r"winerror 127|has no attribute 'grpc_plugin'|failed to connect to aedt via grpc|"
            r"statuscode\.unavailable|already loaded the aedt grpc client",
            re.I,
        ),
    ),
    (
        "AEDT_ENGINE_TERMINATED",
        re.compile(r"engine terminated unexpectedly|com engine non-responsive", re.I),
    ),
    (
        "ONEDRIVE_LOCK",
        re.compile(
            r"(\.prof|\.s2p|aedtresults).{0,120}(read only|being used|access is denied)",
            re.I | re.S,
        ),
    ),
    ("PORT_FAILED", re.compile(r"port.{0,40}(not touch|invalid|failed|error)", re.I | re.S)),
]


def classify(text: str, default: str = "SOLVE_FAILED") -> str:
    """Map AEDT/PyAEDT error text to a stable sub-code."""
    for code, pattern in _SIGNATURES:
        if pattern.search(text or ""):
            return code
    return default


# -- discovery -------------------------------------------------------------------------------
def _grpc_port_from_cmdline(cmdline: list[str]) -> int | None:
    for i, arg in enumerate(cmdline):
        if arg.lower() == "-grpcsrv" and i + 1 < len(cmdline):
            value = cmdline[i + 1].rsplit(":", 1)[-1]
            if value.isdigit():
                return int(value)
    return None


def _grpc_port_from_connections(proc: Any) -> int | None:
    try:
        conns = proc.net_connections(kind="tcp")
    except Exception:
        return None
    listening = {c.laddr.ip: c.laddr.port for c in conns if c.status == "LISTEN" and c.laddr}
    for ip in ("::", "127.0.0.1", "::ffff:127.0.0.1"):
        if ip in listening:
            return int(listening[ip])
    return None


def discover_sessions() -> list[dict[str, Any]]:
    """Running AEDT processes with pid, gRPC port, Student flag and version (psutil scan)."""
    try:
        import psutil
    except ImportError:
        return []
    sessions = []
    for proc in psutil.process_iter(["pid", "name"]):
        name = (proc.info.get("name") or "").lower()
        if name not in AEDT_PROCESS_NAMES:
            continue
        try:
            cmdline = proc.cmdline()
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except psutil.AccessDenied:
            cmdline = []
        port = _grpc_port_from_cmdline(cmdline) or _grpc_port_from_connections(proc)
        m = re.search(r"[\\/]v(\d{2})(\d)(?=[\\/\s]|$)", " ".join(cmdline))
        sessions.append(
            {
                "pid": int(proc.info["pid"]),
                "name": proc.info.get("name"),
                "port": port,
                "student_version": AEDT_PROCESS_NAMES[name],
                "version": f"20{m.group(1)}.{m.group(2)}" if m else "unknown",
                "non_graphical": ("-ng" in cmdline) if cmdline else None,
                "mode": "grpc" if port else "com",
            }
        )
    return sorted(sessions, key=lambda s: s["pid"])


def pid_alive(pid: int) -> bool:
    """True if the process exists and is not a zombie."""
    if pid <= 0:
        return False
    try:
        import psutil

        return bool(psutil.Process(pid).status() != psutil.STATUS_ZOMBIE)
    except ImportError:  # pragma: no cover - psutil ships with PyAEDT
        from ..jobs.worker import pid_alive as basic

        return basic(pid)
    except Exception:
        return False


def kill_tree(pid: int, timeout: float = 15.0) -> bool:
    """Kill `pid` and its descendants. Only call this for processes this tool started."""
    try:
        import psutil

        proc = psutil.Process(pid)
    except Exception:
        return True
    targets = [proc]
    with contextlib.suppress(Exception):
        targets.extend(proc.children(recursive=True))
    for t in targets:
        with contextlib.suppress(Exception):
            t.kill()
    with contextlib.suppress(Exception):
        psutil.wait_procs(targets, timeout=timeout)
    return not pid_alive(pid)


# -- ownership ----------------------------------------------------------------------------------
def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    """Write JSON via a temporary file and an atomic replace (no half-written state)."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def record_owned_session(
    run_dir: Path, *, aedt_pid: int | None, port: int | None, runner_pid: int
) -> None:
    """Record the AEDT session a job launched, so only that session is ever stopped."""
    write_json_atomic(
        run_dir / SESSION_FILE,
        {"aedt_pid": aedt_pid, "port": port, "runner_pid": runner_pid, "owner": "antenna-cli"},
    )


def read_owned_session(run_dir: Path) -> dict[str, Any] | None:
    path = run_dir / SESSION_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("owner") == "antenna-cli" else None


def stop_owned_session(run_dir: Path) -> dict[str, Any]:
    """Stop the runner and the AEDT process a job launched. Never touches other sessions."""
    rec = read_owned_session(run_dir)
    if not rec:
        return {"stopped": []}
    stopped = []
    live = {s["pid"]: s for s in discover_sessions()}
    for key in ("runner_pid", "aedt_pid"):
        pid = rec.get(key)
        if not pid or not pid_alive(int(pid)):
            continue
        if key == "aedt_pid" and int(pid) not in live:
            continue  # pid was reused by something that is not AEDT; leave it alone
        if kill_tree(int(pid)):
            stopped.append({key: pid})
    return {"stopped": stopped}


# -- PyAEDT tuning --------------------------------------------------------------------------------
def _get_pids_by_name_psutil(image_name: str) -> list[int]:
    import psutil

    if image_name not in ("ansysedt.exe", "ansysedtsv.exe"):
        raise ValueError(f"Invalid process name: {image_name}")
    target = image_name.lower()
    return [
        int(p.info["pid"])
        for p in psutil.process_iter(["pid", "name"])
        if (p.info.get("name") or "").lower() == target
    ]


def configure_pyaedt() -> dict[str, bool]:
    """Apply runtime settings: keep AEDT control in our hands and speed up PID lookups.

    * `release_on_exception=False`: PyAEDT must not release the desktop by itself; the
      engine releases it in `finally` (PyAEDT 1.9.0 defaults this to True).
    * psutil-based `_get_pids_by_name_windows` instead of `tasklist` (~2 s per call).
    """
    applied = {"release_on_exception": False, "fast_process_lookup": False}
    with contextlib.suppress(Exception):  # PyAEDT absent or settings moved: keep defaults
        from ansys.aedt.core import settings

        settings.release_on_exception = False
        applied["release_on_exception"] = True
    if sys.platform == "win32":
        with contextlib.suppress(Exception):  # private PyAEDT hook; optional speed-up only
            import psutil  # noqa: F401
            from ansys.aedt.core.generic import general_methods

            if getattr(general_methods, "_get_pids_by_name_windows", None) is not None:
                general_methods._get_pids_by_name_windows = _get_pids_by_name_psutil
                applied["fast_process_lookup"] = True
    return applied


def native_messages(app: Any, limit: int = 200) -> dict[str, list[str]]:
    """AEDT message-manager contents for the app's project/design, by severity."""
    out: dict[str, list[str]] = {}
    try:
        project, design = app.project_name, app.design_name
        for sev, label in MESSAGE_SEVERITIES.items():
            msgs = [str(m) for m in app.odesktop.GetMessages(project, design, sev)]
            out[label] = msgs[-limit:]
    except Exception as exc:
        out["unavailable"] = [f"{type(exc).__name__}: {exc}"]
    return out


def owned_pid_of(app: Any) -> tuple[int | None, int | None]:
    """(AEDT pid, gRPC port) of the session behind a PyAEDT app, when available."""
    pid = port = None
    with contextlib.suppress(Exception):
        desktop = getattr(app, "desktop_class", None) or app
        pid = int(desktop.aedt_process_id) if getattr(desktop, "aedt_process_id", None) else None
        port = int(desktop.port) if getattr(desktop, "port", None) else None
    return pid, port


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}
