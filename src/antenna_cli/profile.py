"""Solver profiles: HFSS Student 2025 R2 or a full Ansys Electronics Desktop.

The active profile is chosen by `ANTENNA_PROFILE`, then by what is installed: a full Ansys
install wins, otherwise Student. Use `antenna --profile student ...` to force one.
"""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from .errors import invalid

ENV_PROFILE = "ANTENNA_PROFILE"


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
_PROFILES = {"student": STUDENT, "ansys": ANS_YS}


def installed(profile: SolverProfile) -> bool:
    return Path(profile.executable).is_file()


def resolve_profile(name: str | None = None) -> SolverProfile:
    """Explicit name, else $ANTENNA_PROFILE, else the first installed profile (full first)."""
    chosen = name or os.environ.get(ENV_PROFILE)
    if chosen:
        return get_profile(chosen)
    if installed(ANS_YS):
        return ANS_YS
    return STUDENT


def get_profile(name: str = "student") -> SolverProfile:
    try:
        return _PROFILES[name]
    except KeyError:
        raise invalid(
            f"unknown solver profile {name!r}; choose from {sorted(_PROFILES)}",
            "UNKNOWN_PROFILE",
        ) from None


def profile_statuses() -> list[dict[str, object]]:
    return [
        {
            "name": p.name,
            "version": p.version,
            "student": p.student_version,
            "executable": p.executable,
            "installed": installed(p),
        }
        for p in _PROFILES.values()
    ]
