"""Versioned public data models. Changing these is a contract change (see CONTRIBUTING)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import SCHEMA_VERSION

Point = tuple[float, float]


class FabClass(StrEnum):
    STANDARD = "standard"  # 6/6 mil
    ADVANCED = "advanced"  # 4/4 mil
    HOBBY = "hobby"  # 10/10 mil


# (minimum trace width, minimum gap) in mm
FAB_RULES: dict[FabClass, tuple[float, float]] = {
    FabClass.STANDARD: (0.1524, 0.1524),
    FabClass.ADVANCED: (0.1016, 0.1016),
    FabClass.HOBBY: (0.254, 0.254),
}

Role = Literal["radiator", "slot", "ground-cut"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Substrate(_Strict):
    id: str
    name: str
    er: float = Field(gt=1.0)
    tand: float = Field(gt=0.0)
    h_mm: float = Field(gt=0.0)
    cu_t_mm: float = Field(default=0.035, gt=0.0)
    source: str | None = None


class Spec(_Strict):
    schema_version: str = SCHEMA_VERSION
    freq_ghz: float = Field(gt=0.0, le=100.0)
    bandwidth_mhz: float = Field(default=0.0, ge=0.0)
    size_mm: tuple[float, float] | None = None
    substrate: str | None = None
    type: str = "auto"
    role: Role = "radiator"
    fab_class: FabClass = FabClass.STANDARD
    s11_max_db: float = Field(default=-10.0, lt=0.0)
    f0_tol_pct: float = Field(default=1.0, gt=0.0, le=50.0)
    gain_min_dbi: float | None = None
    polarization: Literal["linear", "circular"] = "linear"
    flexible: bool = False
    # "resonance": freq_ghz is the centre frequency (narrow-band antennas).
    # "lower_edge": freq_ghz is the lower band edge and bandwidth_mhz extends upward
    # (wideband antennas: disc monopole, Vivaldi). Families set this from the KB.
    match_mode: Literal["resonance", "lower_edge"] = "resonance"
    axial_ratio_max_db: float = Field(default=3.0, gt=0.0)

    @field_validator("size_mm")
    @classmethod
    def _positive_size(cls, v: tuple[float, float] | None) -> tuple[float, float] | None:
        if v is not None and (v[0] <= 0 or v[1] <= 0):
            raise ValueError("size_mm must be positive")
        return v

    def band_ghz(self) -> tuple[float, float]:
        if self.match_mode == "lower_edge":
            return (self.freq_ghz, self.freq_ghz + self.bandwidth_mhz / 1000.0)
        half = self.bandwidth_mhz / 2000.0
        return (self.freq_ghz - half, self.freq_ghz + half)

    def sweep_ghz(self) -> tuple[float, float]:
        """Frequency span to solve: 0.6 x target up to 1.4 x the highest frequency of interest."""
        hi = max(self.freq_ghz, self.band_ghz()[1])
        return (0.6 * self.freq_ghz, 1.4 * hi if self.match_mode == "resonance" else 1.15 * hi)


class PolygonModel(_Strict):
    exterior: list[Point]
    holes: list[list[Point]] = Field(default_factory=list)


class Port(_Strict):
    """Lumped/edge port: a sheet across the feed line at y = y_mm, spanning width_mm in x."""

    x_mm: float
    y_mm: float
    width_mm: float
    edge: Literal["bottom"] = "bottom"


class Via(_Strict):
    """Plated through-hole joining top and bottom copper (e.g. an IFA shorting pin)."""

    x_mm: float
    y_mm: float
    drill_mm: float = Field(gt=0.0)


class Design(_Strict):
    schema_version: str = SCHEMA_VERSION
    name: str
    family: str
    substrate: Substrate
    board_mm: tuple[float, float]
    layers: dict[str, list[PolygonModel]]  # "top" and "bottom" copper
    port: Port
    vias: list[Via] = Field(default_factory=list)
    spec: Spec
    # Build inputs and derived dimensions. `scale` and `match` are the two tuning knobs.
    params: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class Band(_Strict):
    f_low_ghz: float
    f_high_ghz: float


class Metrics(_Strict):
    schema_version: str = SCHEMA_VERSION
    engine: str
    f0_ghz: float
    s11_at_f0_db: float
    s11_min_db: float
    bands_below_threshold: list[Band] = Field(default_factory=list)
    bandwidth_mhz: float = 0.0
    gain_dbi: float | None = None
    efficiency: float | None = None
    spurious_resonances: list[float] = Field(default_factory=list)
    mesh_elements: int | None = None
    converged_delta_s: float | None = None
    # Lowest frequency of the lowest band below the S11 threshold (wideband designs).
    lower_edge_ghz: float | None = None
    # Broadside axial ratio from far-field data (circular polarization); None if not computed.
    axial_ratio_db: float | None = None


class Check(_Strict):
    name: str
    passed: bool
    achieved: float | str | None = None
    required: str | None = None


class Verdict(_Strict):
    schema_version: str = SCHEMA_VERSION
    passed: bool
    engine: str
    checks: list[Check]
    simulated: bool  # False when the engine is a test double
    suggestions: list[str] = Field(default_factory=list)


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"
