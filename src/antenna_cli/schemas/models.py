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
    LAB = "lab"  # 1.0/1.0 mm: home or college-lab etching, 1 mm minimum slot


# (minimum trace width, minimum gap) in mm
FAB_RULES: dict[FabClass, tuple[float, float]] = {
    FabClass.STANDARD: (0.1524, 0.1524),
    FabClass.ADVANCED: (0.1016, 0.1016),
    FabClass.HOBBY: (0.254, 0.254),
    FabClass.LAB: (1.0, 1.0),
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
    """A feed port on the bottom board edge (lumped or wave), or a unit-cell Floquet port.

    `x_mm`/`y_mm` locate the port centre; `width_mm` spans the feed line in x. Wave ports
    also use `height_mm`; Floquet ports use their own unit cell.
    """

    x_mm: float
    y_mm: float
    width_mm: float
    edge: Literal["bottom"] = "bottom"
    kind: Literal["lumped", "wave", "floquet"] = "lumped"
    name: str = "P1"
    impedance_ohm: float = Field(default=50.0, gt=0.0)
    reference: str = "bottom"
    height_mm: float | None = Field(default=None, gt=0.0)


class LumpedElement(_Strict):
    """A lumped RLC or a resistive sheet on a copper polygon, with named states.

    `states` maps a state name to the values used in it (for example
    ``{"on": {"r_ohm": 1.0}, "off": {"c_pf": 0.1}}``). Fields not named in a state
    keep their base value.
    """

    name: str
    polygon: PolygonModel
    kind: Literal["rlc", "impedance"] = "rlc"
    connection: Literal["series", "parallel"] = "series"
    r_ohm: float = Field(default=0.0, ge=0.0)
    l_nh: float = Field(default=0.0, ge=0.0)
    c_pf: float = Field(default=0.0, ge=0.0)
    impedance_ohm_sq: float = Field(default=0.0, ge=0.0)
    states: dict[str, dict[str, float]] = Field(default_factory=dict)


class Phantom(_Strict):
    """Flat tissue phantom for SAR studies (C8)."""

    tissue: Literal["muscle", "skin", "fat"] = "muscle"
    distance_mm: float = Field(default=5.0, ge=0.0)
    thickness_mm: float = Field(default=20.0, gt=0.0)
    input_power_w: float = Field(default=1.0, gt=0.0)


class BoundaryRecipe(_Strict):
    """How the HFSS air region and any symmetry are built."""

    type: Literal["radiation", "pml", "febi"] = "radiation"
    symmetry: Literal["none", "perfect_e", "perfect_h"] = "none"
    lattice: bool = False
    air_margin_fraction: float = Field(default=0.25, gt=0.0, le=1.0)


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
    # v2 additions; `port` remains the primary feed so v1 design files keep loading.
    ports: list[Port] = Field(default_factory=list)
    lumped: list[LumpedElement] = Field(default_factory=list)
    boundary: BoundaryRecipe = Field(default_factory=BoundaryRecipe)
    phantom: Phantom | None = None
    vias: list[Via] = Field(default_factory=list)
    spec: Spec
    # Build inputs and derived dimensions. `scale` and `match` are the two tuning knobs.
    params: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)

    def all_ports(self) -> list[Port]:
        """Every feed: `ports` when given, else the single v1 `port`."""
        return list(self.ports) if self.ports else [self.port]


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
    # Q from the input-impedance derivative (Yaghjian-Best), and its -10 dB bandwidth.
    q_factor: float | None = None
    q_bandwidth_mhz: float | None = None
    # Far-field quantities (IEEE 145 names) when a far-field solve produced them.
    directivity_dbi: float | None = None
    realized_gain_dbi: float | None = None
    total_efficiency: float | None = None
    front_to_back_db: float | None = None
    hpbw_e_deg: float | None = None
    hpbw_h_deg: float | None = None
    isolation_db: float | None = None
    peak_sar_1g_w_kg: float | None = None
    peak_sar_10g_w_kg: float | None = None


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
    simulated: bool  # True for HFSS solves
    suggestions: list[str] = Field(default_factory=list)


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


ValidationStatus = Literal["pass", "fail", "warn", "not_run", "skipped"]


class GateCheck(_Strict):
    """One measurable validation check: what was measured, what was required, and its evidence."""

    id: str
    status: ValidationStatus
    measured: Any = None
    expected: str | None = None
    units: str | None = None
    source: str | None = None
    evidence: list[str] = Field(default_factory=list)
    message: str | None = None


class ValidationGate(_Strict):
    id: str
    status: ValidationStatus
    checks: list[GateCheck] = Field(default_factory=list)


class ValidationReport(_Strict):
    """The five evidence gates from the plan, plus the run's evidence level."""

    schema_version: str = "2"
    run_id: str
    overall: ValidationStatus
    gates: list[ValidationGate] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    engine: str
    simulated: bool


class ArtifactHash(_Strict):
    path: str
    sha256: str
    bytes: int


class RunManifest(_Strict):
    """Reproducibility record for one run; artifact hashes make tampering visible."""

    schema_version: str = "2"
    run_id: str
    tool: dict[str, Any]
    created_utc: str
    request: dict[str, Any] = Field(default_factory=dict)
    spec_hash: str
    design_hash: str
    family: str
    engine: dict[str, Any]
    materials: list[dict[str, Any]] = Field(default_factory=list)
    mesh: dict[str, Any] = Field(default_factory=dict)
    artifacts: list[ArtifactHash] = Field(default_factory=list)
    timing: dict[str, float] = Field(default_factory=dict)
    validation: dict[str, Any] = Field(default_factory=dict)
    status: str = "done"
