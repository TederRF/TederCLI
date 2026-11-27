"""Single-feed circularly polarized patch: square patch with two truncated corners.

Fed at the centre of one edge through an inset microstrip feed (edge resistance -> 50 ohm).
Circular polarization is only confirmed by the axial-ratio check, which needs far-field data.
"""

from __future__ import annotations

from typing import ClassVar

from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..geometry import rect
from ..schemas import FAB_RULES, Design, Spec, Substrate
from ..synth import equations as eq
from .base import (
    FEED_MIN_LENGTH_MM,
    Family,
    board_or_error,
    feed_width_mm,
    full_ground,
    inset_margin_mm,
    make_design,
)


def square_patch_side_mm(freq_ghz: float, er: float, h_mm: float, iterations: int = 8) -> float:
    """Side of a square patch (W = L) resonant at freq, by fixed-point iteration."""
    side = eq.patch_width_mm(freq_ghz, er)
    for _ in range(iterations):
        side = eq.patch_length_mm(freq_ghz, er, side, h_mm)
    return float(side)


class TruncatedCornerPatch(Family):
    id: ClassVar[str] = "patch-cp-truncated"
    type_id: ClassVar[str] = "patch-cp-truncated"
    feed_id: ClassVar[str] = "microstrip-inset"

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
        er, h, f = substrate.er, substrate.h_mm, spec.freq_ghz
        notes = eq.check_substrate_thickness(h, f, er)
        side0 = square_patch_side_mm(f, er, h)
        side = side0 * scale
        q = eq.patch_q_estimate(f, er, h)
        cut = eq.truncated_corner_mm(side, q)
        r_edge = eq.patch_edge_resistance(f, er, side, h)
        wf = feed_width_mm(substrate)
        # A quarter-wave transformer from R_edge (often > 400 ohm) needs a ~150 ohm line that is
        # too thin to etch on thick substrates, so the feed is inset instead (same law as the
        # rectangular patch: R = R_edge cos^2(pi y0 / L)).
        y_in = min(eq.inset_depth_mm(side0, r_edge) * min(max(match, 0.3), 2.0), 0.4 * side)
        gap = max(0.5, wf / 4, FAB_RULES[spec.fab_class][1])
        lf = max(FEED_MIN_LENGTH_MM, 3 * wf)
        m = inset_margin_mm(substrate, f)
        board = board_or_error(spec, side + 2 * m, lf + side + m, self.id)
        xc = board[0] / 2
        y0 = lf
        x0, x1, y1 = xc - side / 2, xc + side / 2, y0 + side
        # Truncate the bottom-right and top-left corners.
        patch = Polygon(
            [(x0, y0), (x1 - cut, y0), (x1, y0 + cut), (x1, y1), (x0 + cut, y1), (x0, y1 - cut)]
        )
        if y_in > 0:
            patch = patch.difference(
                rect(xc - wf / 2 - gap, y0 - 1e-3, xc + wf / 2 + gap, y0 + y_in)
            )
        top = unary_union([patch, rect(xc - wf / 2, 0.0, xc + wf / 2, y0 + y_in + 0.02)])
        return make_design(
            name=f"patch_cp_{f:g}GHz",
            family=self.id,
            spec=spec.model_copy(update={"polarization": "circular"}),
            substrate=substrate,
            board=board,
            top=top,
            bottom=full_ground(board),
            feed_x=xc,
            feed_w=wf,
            params={
                "scale": scale,
                "match": match,
                "side_mm": side,
                "side_nominal_mm": side0,
                "corner_cut_mm": cut,
                "q_estimate": q,
                "edge_resistance_ohm": r_edge,
                "inset_depth_mm": y_in,
                "inset_gap_mm": gap,
                "feed_w_mm": wf,
            },
            notes=[
                *notes,
                "circular polarization must be confirmed with the axial-ratio check (--farfield)",
            ],
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["side_nominal_mm"] / p["side_mm"])
