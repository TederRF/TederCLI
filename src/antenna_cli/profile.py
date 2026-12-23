"""Solver profiles: HFSS Student 2025 R2 or a full Ansys Electronics Desktop 2024 R1 or later.

The active profile is chosen by `ANTENNA_PROFILE`, then by what is installed: a full Ansys
install wins, otherwise Student. Use `antenna --profile student ...` to force one.

Full installs are found through the `ANSYSEM_ROOT<vvv>` variables the Ansys installer sets
(for example `ANSYSEM_ROOT241` for 2024 R1). The newest supported one is used unless
`ANTENNA_AEDT_VERSION` (for example `2025.2`) selects another.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from .errors import invalid

ENV_PROFILE = "ANTENNA_PROFILE"
ENV_AEDT_VERSION = "ANTENNA_AEDT_VERSION"
# Oldest full AEDT release this tool is verified against.
MIN_AEDT_VERSION = (2024, 1)
_ROOT_VAR = re.compile(r"^ANSYSEM_ROOT(\d{2})(\d)$")
_VERSION_TEXT = re.compile(r"^(?:20)?(\d{2})\s*(?:\.|r|R)?\s*(\d)$")


class SolverProfile(BaseModel):
    """Limits and `Hfss(...)` launch flags for one HFSS licence level."""

    model_config = ConfigDict(frozen=True)

    name: str
    version: str = "2025.2"
    student_version: bool = True
    remove_lock: bool = True
    grpc_secure_mode: bool = False
    max_volume_elements: int = 64_000
    max_surface_elements: int = 8_000
    cores: int = 4
    tasks: int = 1
    executable: str = r"C:\Program Files\ANSYS Inc\ANSYS Student\v252\AnsysEM\ansysedtsv.exe"
    # Heuristic safety factor: warn above this fraction of a cap.
    warn_fraction: float = 0.7

    @property
    def label(self) -> str:
        return "HFSS Student" if self.student_version else "Ansys HFSS"

    @property
    def capped(self) -> bool:
        """True when the licence imposes the Student mesh caps."""
        return self.student_version

    @property
    def core_count(self) -> int:
        """Cores to give the solver: the profile cap, bounded by this machine."""
        if self.student_version:
            return self.cores
        return max(1, min(self.cores, os.cpu_count() or self.cores))


STUDENT = SolverProfile(name="student")
# Full Ansys Electronics Desktop. No Student caps; the licence allows one local solver.
ANS_YS = SolverProfile(
    name="ansys",
    version="2024.1",
    student_version=False,
    max_volume_elements=10_000_000,
    max_surface_elements=2_000_000,
    cores=16,
    executable=r"C:\Program Files\AnsysEM\v241\Win64\ansysedt.exe",
)
_PROFILE_NAMES = ("ansys", "student")


def installed(profile: SolverProfile) -> bool:
    return Path(profile.executable).is_file()


def parse_aedt_version(text: str) -> tuple[int, int]:
    """`2025.2`, `25.2`, `252` or `2025R2` -> (2025, 2)."""
    m = _VERSION_TEXT.match(text.strip().replace(" ", ""))
    if not m:
        raise invalid(f"cannot read AEDT version {text!r}; use the form 2025.2", "BAD_AEDT_VERSION")
    return 2000 + int(m.group(1)), int(m.group(2))


def _version_key(version: tuple[int, int]) -> str:
    return f"{version[0]}.{version[1]}"


def _default_executable(version: tuple[int, int]) -> Path:
    """Where the Ansys installer puts AEDT when no ANSYSEM_ROOT variable says otherwise."""
    tag = f"v{version[0] % 100}{version[1]}"
    if sys.platform == "win32":
        return Path(rf"C:\Program Files\AnsysEM\{tag}\Win64\ansysedt.exe")
    return Path(f"/usr/ansys_inc/{tag}/AnsysEM/ansysedt")


def full_installs(environ: Mapping[str, str] | None = None) -> dict[str, Path]:
    """Full AEDT installs at or above MIN_AEDT_VERSION, oldest first: {"2024.1": exe}.

    Read from `ANSYSEM_ROOT<vvv>` variables. Student installs use `ANSYSEMSV_ROOT<vvv>`
    and are not listed here.
    """
    env = os.environ if environ is None else environ
    found: dict[tuple[int, int], Path] = {}
    for key, value in env.items():
        m = _ROOT_VAR.match(key.upper())
        if not m or not value:
            continue
        version = (2000 + int(m.group(1)), int(m.group(2)))
        if version < MIN_AEDT_VERSION:
            continue
        exe = "ansysedt.exe" if sys.platform == "win32" else "ansysedt"
        found[version] = Path(value) / exe
    return {_version_key(v): found[v] for v in sorted(found)}


def full_ansys_profile(environ: Mapping[str, str] | None = None) -> SolverProfile:
    """The full-AEDT profile: $ANTENNA_AEDT_VERSION, else the newest installed, else 2024 R1."""
    env = os.environ if environ is None else environ
    installs = full_installs(env)
    wanted = env.get(ENV_AEDT_VERSION, "").strip()
    if wanted:
        version = parse_aedt_version(wanted)
        if version < MIN_AEDT_VERSION:
            raise invalid(
                f"AEDT {_version_key(version)} is older than the supported minimum "
                f"{_version_key(MIN_AEDT_VERSION)}",
                "AEDT_TOO_OLD",
            )
        key = _version_key(version)
        exe = installs.get(key, _default_executable(version))
        return ANS_YS.model_copy(update={"version": key, "executable": str(exe)})
    for key, exe in reversed(installs.items()):
        if exe.is_file():
            return ANS_YS.model_copy(update={"version": key, "executable": str(exe)})
    return ANS_YS


def resolve_profile(name: str | None = None) -> SolverProfile:
    """Explicit name, else $TEDERCLI_PROFILE / $ANTENNA_PROFILE, else first installed profile."""
    chosen = name or os.environ.get("TEDERCLI_PROFILE") or os.environ.get(ENV_PROFILE)
    if chosen:
        return get_profile(chosen)
    full = full_ansys_profile()
    if installed(full):
        return full
    return STUDENT


def get_profile(name: str = "student") -> SolverProfile:
    if name == "student":
        return STUDENT
    if name == "ansys":
        return full_ansys_profile()
    raise invalid(
        f"unknown solver profile {name!r}; choose from {sorted(_PROFILE_NAMES)}",
        "UNKNOWN_PROFILE",
    )


def profile_statuses() -> list[dict[str, object]]:
    """Every profile this machine could use: Student plus each full AEDT install found."""
    fulls = [
        ANS_YS.model_copy(update={"version": key, "executable": str(exe)})
        for key, exe in full_installs().items()
    ] or [ANS_YS]
    return [
        {
            "name": p.name,
            "version": p.version,
            "student": p.student_version,
            "executable": p.executable,
            "installed": installed(p),
        }
        for p in [STUDENT, *fulls]
    ]
