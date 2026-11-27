"""Solver profiles. The default `student` profile encodes the HFSS Student limits."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .errors import invalid


class SolverProfile(BaseModel):
    """Limits and mandatory flags for one HFSS licence level."""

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


STUDENT = SolverProfile(name="student")

_PROFILES = {"student": STUDENT}


def get_profile(name: str = "student") -> SolverProfile:
    try:
        return _PROFILES[name]
    except KeyError:
        raise invalid(f"unknown solver profile {name!r}", "UNKNOWN_PROFILE") from None
