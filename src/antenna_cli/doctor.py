"""Environment checks. Read-only: never starts or stops any process."""

from __future__ import annotations

import importlib
import importlib.metadata
import os
import platform
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import __version__
from ._proc import ENV_PYTHON, is_frozen, runtime_python
from .profile import SolverProfile, profile_statuses, resolve_profile

REQUIRED = ["numpy", "pydantic", "shapely", "PIL", "yaml", "click", "contourpy"]
OPTIONAL = {
    "gerbonara": "fab (Gerber export)",
    "ezdxf": "fab (DXF export)",
    "vtracer": "image (SVG curve tracing)",
    "pyclipr": "image (Clipper2 integer polygon offsetting)",
    "onnxruntime": "image-seg (optional CPU quantized ONNX segmentation)",
    "matplotlib": "plot (PNG/SVG plots)",
    "mcp": "mcp (agent server)",
    "optuna": "optimize (Optuna TPE backend)",
    "ansys.aedt.core": "hfss (PyAEDT)",
}
GRPC_PORT = 50051
AEDT_NAME_HINTS = ("ansys", "aedt", "hfsscomengine")


def _check(name: str, status: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "status": status, "detail": detail, **extra}


def _probe_pyaedt(python: list[str]) -> tuple[bool, str]:
    """PyAEDT version in an external runtime (used by a frozen app or ANTENNA_PYTHON)."""
    try:
        out = subprocess.run(  # noqa: S603 - caller-selected Python, fixed argv
            [*python, "-c", "import importlib.metadata as m; print(m.version('pyaedt'))"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    if out.returncode == 0 and out.stdout.strip():
        return True, f"PyAEDT {out.stdout.strip()} in {python[0]}"
    lines = (out.stderr or out.stdout).strip().splitlines()
    return False, lines[-1] if lines else f"exited {out.returncode}"


def _import_version(mod: str) -> tuple[bool, str]:
    try:
        m = importlib.import_module(mod)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    pkg = mod.split(".")[0]
    try:
        return True, importlib.metadata.version(pkg)
    except importlib.metadata.PackageNotFoundError:
        return True, str(getattr(m, "__version__", "installed"))


def system_tool(name: str) -> str:
    """Absolute path of a Windows system tool (avoids PATH lookups)."""
    return str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / name)


def aedt_processes() -> list[dict[str, Any]]:
    """Running AEDT sessions: psutil scan (pid, gRPC port, Student flag, version), else `tasklist`."""
    if platform.system() != "Windows":
        return []
    try:
        import psutil  # noqa: F401

        from .engine.aedt_session import discover_sessions

        return discover_sessions()
    except ImportError:
        pass
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, absolute path
            [system_tool("tasklist.exe"), "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and any(h in parts[0].lower() for h in AEDT_NAME_HINTS):
            found.append({"name": parts[0], "pid": int(parts[1]) if parts[1].isdigit() else None})
    return found


def port_free(port: int = GRPC_PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) != 0


SKIP_DIRS = {".git", "__pycache__", "node_modules", ".pyaedt_lib", ".deps", ".mypy_cache"}
LOCK_SCAN_MAX_DEPTH = 4
LOCK_SCAN_MAX_DIRS = 3000


def lock_files(root: Path) -> list[str]:
    """Find stale `.lock` files under `root` with a depth and size cap (the tree may be huge)."""
    found: list[str] = []
    base_depth = len(root.parts)
    for seen, (dirpath, dirnames, filenames) in enumerate(os.walk(root), start=1):
        depth = len(Path(dirpath).parts) - base_depth
        dirnames[:] = [
            d
            for d in dirnames
            if d not in SKIP_DIRS and not d.startswith(".venv") and depth < LOCK_SCAN_MAX_DEPTH
        ]
        found += [str(Path(dirpath) / f) for f in filenames if f.endswith(".lock")]
        if seen >= LOCK_SCAN_MAX_DIRS or len(found) >= 20:
            break
    return found[:20]


def _installed_versions() -> dict[str, str]:
    """AEDT installs PyAEDT can see, e.g. {'2025.2SV': 'C:\\...\\ANSYS Student\\v252\\AnsysEM'}."""
    try:
        from ansys.aedt.core.internal.aedt_versions import aedt_versions

        return {str(k): str(v) for k, v in aedt_versions.installed_versions.items()}
    except Exception:
        return {}


def run_doctor(profile: SolverProfile | None = None, *, cwd: Path | None = None) -> dict[str, Any]:
    profile = profile or resolve_profile()
    checks: list[dict[str, Any]] = []
    py_ok = sys.version_info >= (3, 12)
    checks.append(
        _check("python", "pass" if py_ok else "fail", f"{platform.python_version()} (need >= 3.12)")
    )
    for mod in REQUIRED:
        ok, detail = _import_version(mod)
        checks.append(_check(f"package:{mod}", "pass" if ok else "fail", detail))
    external_runtime = bool(os.environ.get(ENV_PYTHON)) or is_frozen()
    for mod, purpose in OPTIONAL.items():
        if mod == "ansys.aedt.core" and external_runtime:
            continue  # reported as hfss:python_runtime below
        ok, detail = _import_version(mod)
        checks.append(
            _check(
                f"package:{mod}",
                "pass" if ok else "warn",
                detail if ok else f"missing; needed for {purpose}",
            )
        )

    hfss: dict[str, Any] = {"profile": profile.name}
    if platform.system() == "Windows":
        exe = Path(profile.executable)
        exe_ok = exe.is_file()
        hfss["executable"] = str(exe)
        checks.append(
            _check(
                "hfss:executable",
                "pass" if exe_ok else "warn",
                str(exe) if exe_ok else f"not found: {exe}",
            )
        )
        if exe_ok:
            version_dir = exe.parent.parent.name  # e.g. v252
            year, release = profile.version.split(".")
            expected = f"v{year[-2:]}{release}"  # 2025.2 -> v252
            checks.append(
                _check(
                    "hfss:version",
                    "pass" if version_dir == expected else "warn",
                    f"install folder {version_dir}, profile expects {expected}",
                )
            )
        procs = aedt_processes()
        checks.append(
            _check(
                f"hfss:stale_processes:{profile.name}",
                "pass" if not procs else "warn",
                "none running"
                if not procs
                else f"{len(procs)} AEDT session(s) running; the tool uses one. "
                "The tool never stops sessions it did not start (see `antenna hfss cleanup`)",
                processes=procs,
            )
        )
        checks.append(
            _check(
                f"hfss:port_{GRPC_PORT}",
                "pass" if port_free() else "warn",
                "free"
                if port_free()
                else f"in use; a stale AEDT session may block gRPC port {GRPC_PORT}",
            )
        )
        locks = lock_files(cwd or Path.cwd())
        checks.append(
            _check(
                "hfss:lock_files",
                "pass" if not locks else "warn",
                "none" if not locks else f"{len(locks)} .lock file(s) under the working folder",
                files=locks,
            )
        )
        if external_runtime:
            py = runtime_python()
            if py is None:
                external_ok, detail = (
                    False,
                    (
                        f"no Python with PyAEDT in this frozen build; set {ENV_PYTHON} to a "
                        "Python 3.12 with `pip install antenna-cli[hfss]`"
                    ),
                )
            else:
                external_ok, detail = _probe_pyaedt(py)
                hfss["runtime_python"] = py[0]
            checks.append(
                _check(
                    "hfss:python_runtime",
                    "pass" if external_ok else "warn",
                    detail,
                )
            )
            pyaedt_ok = external_ok
        else:
            pyaedt_ok = any(
                c["name"] == "package:ansys.aedt.core" and c["status"] == "pass" for c in checks
            )
        hfss["ready"] = exe_ok and pyaedt_ok
        hfss["sessions"] = procs
        if pyaedt_ok and not external_runtime:
            hfss["installed_versions"] = _installed_versions()
    else:
        checks.append(
            _check(
                "hfss:platform",
                "warn",
                f"{profile.label} runs on Windows; run this tool on the Windows host that has Ansys installed",
            )
        )
        hfss["ready"] = False
    hfss["profiles"] = profile_statuses()
    hfss["limits"] = {
        "max_volume_elements": profile.max_volume_elements,
        "max_surface_elements": profile.max_surface_elements,
        "cores": profile.cores,
        "tasks": profile.tasks,
        "flags": {
            "version": profile.version,
            "student_version": profile.student_version,
            "remove_lock": profile.remove_lock,
            "grpc_secure_mode": profile.grpc_secure_mode,
        },
    }
    return {
        "ok": all(c["status"] != "fail" for c in checks),
        "version": __version__,
        "checks": checks,
        "hfss": hfss,
    }
