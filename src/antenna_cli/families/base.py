"""Family plugin API.

A family turns a `Spec` plus a substrate (and optionally a traced outline) into a
`Design`. Third-party packages register families under the `antenna_cli.families`
entry-point group.

Tuning knobs, shared by every family:

* `scale`: multiplies the resonant dimension (patch length, monopole length, slot length,
  or the outline size). Resonance moves roughly as 1/scale.
* `match`: multiplies the matching dimension (inset depth, feed offset). 1.0 is the
  analytic starting value.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import Any, ClassVar

from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from ..errors import AntennaError, ExitCode, invalid
from ..geometry import from_models, rect, to_models
from ..schemas import Design, PolygonModel, Port, Spec, Substrate, Via
from ..synth import equations as eq

FEED_MIN_LENGTH_MM = 8.0  # room for an edge-launch connector footprint


class Family(ABC):
    """Base class for antenna families."""

    id: ClassVar[str]
    type_id: ClassVar[str]
    feed_id: ClassVar[str]
    needs_outline: ClassVar[bool] = False
    # A family is in the supported catalogue only when its real-HFSS evidence passes.
    supported: ClassVar[bool] = True

    @abstractmethod
    def build(
        self,
        spec: Spec,
        substrate: Substrate,
        *,
        outline: BaseGeometry | None = None,
        scale: float = 1.0,
        match: float = 1.0,
        simplify_factor: float = 1.0,
    ) -> Design:
        """Create a design. Must be deterministic and must not mutate its inputs."""

    @abstractmethod
    def f0_model(self, design: Design) -> float:
        """Analytic estimate of the primary resonance in GHz (used by the fake engine)."""

    def param_bounds(self, design: Design) -> dict[str, tuple[float, float]]:
        """Tunable parameters and bounds for the optimizer. Families may add their own."""
        return {"scale": (0.7, 1.3), "match": (0.5, 2.0)}

    def rebuild_params(self, design: Design, params: dict[str, float]) -> Design:
        """Rebuild with optimizer-chosen parameters (default: scale and match)."""
        allowed = set(self.param_bounds(design))
        unknown = set(params) - allowed
        if unknown:
            raise invalid(
                f"{self.id} does not tune {sorted(unknown)}; tunable: {sorted(allowed)}",
                "PARAM_NOT_TUNABLE",
            )
        return self.build(
            design.spec,
            design.substrate,
            outline=self._outline(design),
            scale=params.get("scale", float(design.params.get("scale", 1.0))),
            match=params.get("match", float(design.params.get("match", 1.0))),
            simplify_factor=float(design.params.get("simplify_factor", 1.0)),
        )

    @staticmethod
    def _outline(design: Design) -> BaseGeometry | None:
        if "outline" not in design.params:
            return None
        return from_models([PolygonModel(**p) for p in design.params["outline"]])

    def match_error(self, design: Design) -> float:
        """Dimensionless mismatch (0 = ideal) used only by the fake engine."""
        return abs(float(design.params.get("match", 1.0)) - 1.0)

    def rebuild(
        self, design: Design, *, scale: float | None = None, match: float | None = None
    ) -> Design:
        """Rebuild `design` with new tuning knobs, keeping every other build input."""
        outline = None
        if "outline" in design.params:
            outline = from_models([PolygonModel(**p) for p in design.params["outline"]])
        return self.build(
            design.spec,
            design.substrate,
            outline=outline,
            scale=scale if scale is not None else float(design.params.get("scale", 1.0)),
            match=match if match is not None else float(design.params.get("match", 1.0)),
            simplify_factor=float(design.params.get("simplify_factor", 1.0)),
        )


def feed_width_mm(substrate: Substrate) -> float:
    return eq.microstrip_width_for_z0(50.0, substrate.er, substrate.h_mm)


def board_or_error(spec: Spec, need_w: float, need_h: float, family: str) -> tuple[float, float]:
    """Return the board size; fail with a clear message if the spec size is too small."""
    if spec.size_mm is None:
        return (round(need_w, 3), round(need_h, 3))
    w, h = spec.size_mm
    if need_w > w + 1e-9 or need_h > h + 1e-9:
        raise AntennaError(
            f"{family} at {spec.freq_ghz} GHz needs about {need_w:.1f} x {need_h:.1f} mm "
            f"but the size limit is {w:.1f} x {h:.1f} mm",
            code=ExitCode.INVALID_INPUT,
            subcode="SIZE_TOO_SMALL",
            details={"need_mm": [round(need_w, 2), round(need_h, 2)], "limit_mm": [w, h]},
        )
    return (w, h)


def make_design(
    *,
    name: str,
    family: str,
    spec: Spec,
    substrate: Substrate,
    board: tuple[float, float],
    top: BaseGeometry,
    bottom: BaseGeometry,
    feed_x: float,
    feed_w: float,
    params: dict[str, Any],
    notes: list[str],
    vias: list[Via] | None = None,
    match_mode: str | None = None,
) -> Design:
    if top.is_empty:
        raise invalid("design has no top copper", "EMPTY_DESIGN")
    if match_mode is not None and match_mode != spec.match_mode:
        spec = spec.model_copy(update={"match_mode": match_mode})
    return Design(
        name=name,
        family=family,
        substrate=substrate,
        board_mm=(float(board[0]), float(board[1])),
        layers={"top": to_models(top), "bottom": to_models(bottom)},
        port=Port(x_mm=feed_x, y_mm=0.0, width_mm=feed_w),
        vias=vias or [],
        spec=spec,
        params=params,
        notes=notes,
    )


def outline_to_params(outline: BaseGeometry | None) -> list[dict[str, Any]] | None:
    if outline is None:
        return None
    return [m.model_dump(mode="json") for m in to_models(outline)]


def inset_margin_mm(substrate: Substrate, freq_ghz: float) -> float:
    """Board margin around the radiator (about three substrate thicknesses, at least 3 mm)."""
    return max(3.0, 3 * substrate.h_mm, 0.03 * eq.wavelength_mm(freq_ghz))


def is_finite(*vals: float) -> bool:
    return all(math.isfinite(v) for v in vals)


def full_ground(board: tuple[float, float]) -> Polygon:
    return rect(0.0, 0.0, board[0], board[1])
