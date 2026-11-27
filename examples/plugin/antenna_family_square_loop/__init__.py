"""Example out-of-tree family: a printed square loop over a full ground plane.

Register it in your own package's pyproject.toml:

    [project.entry-points."antenna_cli.families"]
    square-loop = "antenna_family_square_loop:SquareLoop"

then `antenna families list` shows it. This example exists to document the plugin API;
its f0 model is a one-wavelength loop perimeter estimate, not a validated design.
"""

from __future__ import annotations

import math
from typing import ClassVar

from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from antenna_cli.families.base import (
    FEED_MIN_LENGTH_MM,
    Family,
    board_or_error,
    feed_width_mm,
    full_ground,
    inset_margin_mm,
    make_design,
)
from antenna_cli.geometry import rect
from antenna_cli.schemas import Design, Spec, Substrate
from antenna_cli.synth import equations as eq


class SquareLoop(Family):
    id: ClassVar[str] = "square-loop"
    type_id: ClassVar[str] = "patch-rect"  # reuse an existing KB type for scoring
    feed_id: ClassVar[str] = "microstrip-line"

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
        eeff = (substrate.er + 1) / 2
        side0 = eq.wavelength_mm(spec.freq_ghz) / math.sqrt(eeff) / 4
        side = side0 * scale
        trace = max(1.0, side / 15)
        wf = feed_width_mm(substrate)
        lf = FEED_MIN_LENGTH_MM
        m = inset_margin_mm(substrate, spec.freq_ghz)
        board = board_or_error(spec, side + 2 * m, lf + side + m, self.id)
        xc = board[0] / 2
        outer = rect(xc - side / 2, lf, xc + side / 2, lf + side)
        loop = outer.difference(
            rect(xc - side / 2 + trace, lf + trace, xc + side / 2 - trace, lf + side - trace)
        )
        feed = rect(xc - wf / 2, 0.0, xc + wf / 2, lf + 0.02)
        return make_design(
            name=f"square_loop_{spec.freq_ghz:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=unary_union([loop, feed]),
            bottom=full_ground(board),
            feed_x=xc,
            feed_w=wf,
            params={
                "scale": scale,
                "match": match,
                "side_mm": side,
                "side_nominal_mm": side0,
                "feed_w_mm": wf,
            },
            notes=["example plugin; not a validated design"],
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["side_nominal_mm"] / p["side_mm"])
