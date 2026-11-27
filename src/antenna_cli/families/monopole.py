"""Printed monopole with a partial ground plane (rectangular radiator)."""

from __future__ import annotations

from typing import ClassVar

from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..geometry import rect
from ..schemas import Design, Spec, Substrate
from ..synth import equations as eq
from .base import (
    FEED_MIN_LENGTH_MM,
    Family,
    board_or_error,
    feed_width_mm,
    inset_margin_mm,
    make_design,
)

RADIATOR_GROUND_GAP_MM = 1.0
MATCH_MIN, MATCH_MAX = 0.5, 2.0


def ground_length_mm(freq_ghz: float, match: float) -> float:
    """Partial-ground length; `match` scales it (the main matching knob for monopoles)."""
    base = max(FEED_MIN_LENGTH_MM, 0.08 * eq.wavelength_mm(freq_ghz))
    return base * min(max(match, MATCH_MIN), MATCH_MAX)


class PrintedMonopole(Family):
    id: ClassVar[str] = "monopole-printed"
    type_id: ClassVar[str] = "monopole-printed"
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
        er, h, f = substrate.er, substrate.h_mm, spec.freq_ghz
        notes = eq.check_substrate_thickness(h, f, er)
        lm0 = eq.monopole_length_mm(f, er)
        lm = lm0 * scale
        wr = 0.6 * lm0
        wf = feed_width_mm(substrate)
        lg = ground_length_mm(f, match)
        m = inset_margin_mm(substrate, f)
        y_start = lg + RADIATOR_GROUND_GAP_MM
        need_w = max(wr + 2 * m, 0.3 * eq.wavelength_mm(f))
        board = board_or_error(spec, need_w, y_start + lm + m, self.id)
        xc = board[0] / 2
        radiator = rect(xc - wr / 2, y_start, xc + wr / 2, y_start + lm)
        feed = rect(xc - wf / 2, 0.0, xc + wf / 2, y_start + 0.02)
        top = unary_union([radiator, feed])
        bottom = rect(0.0, 0.0, board[0], lg)
        params = {
            "scale": scale,
            "match": match,
            "radiator_w_mm": wr,
            "radiator_l_mm": lm,
            "radiator_l_nominal_mm": lm0,
            "feed_w_mm": wf,
            "ground_l_mm": lg,
        }
        return make_design(
            name=f"monopole_printed_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=top,
            bottom=bottom,
            feed_x=xc,
            feed_w=wf,
            params=params,
            notes=notes,
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["radiator_l_nominal_mm"] / p["radiator_l_mm"])
