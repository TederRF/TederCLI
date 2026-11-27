"""Microstrip-fed rectangular slot in a full ground plane."""

from __future__ import annotations

import math
from typing import ClassVar

from shapely.geometry.base import BaseGeometry

from ..geometry import rect
from ..schemas import Design, Spec, Substrate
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


def stub_length_mm(substrate: Substrate, freq_ghz: float, feed_w: float) -> float:
    """Quarter-guided-wavelength open stub measured from the slot centre."""
    eeff = eq.microstrip_eeff(substrate.er, feed_w, substrate.h_mm)
    return eq.wavelength_mm(freq_ghz) / math.sqrt(eeff) / 4


class MicrostripSlot(Family):
    id: ClassVar[str] = "slot"
    type_id: ClassVar[str] = "slot"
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
        ls0 = eq.slot_length_mm(f, er)
        ls = ls0 * scale
        ws = max(ls / 12, 1.0)
        wf = feed_width_mm(substrate)
        lf = max(FEED_MIN_LENGTH_MM, 3 * wf)
        ys = lf + ws / 2
        stub0 = stub_length_mm(substrate, f, wf)
        m = inset_margin_mm(substrate, f)
        stub = stub0 * match
        board = board_or_error(spec, ls + 2 * m, ys + max(stub, ws) + m, self.id)
        xc = board[0] / 2
        stub = min(stub, board[1] - m - ys)
        slot = rect(xc - ls / 2, ys - ws / 2, xc + ls / 2, ys + ws / 2)
        top = rect(xc - wf / 2, 0.0, xc + wf / 2, ys + stub)
        bottom = full_ground(board).difference(slot)
        params = {
            "scale": scale,
            "match": match,
            "slot_l_mm": ls,
            "slot_l_nominal_mm": ls0,
            "slot_w_mm": ws,
            "stub_mm": stub,
            "feed_w_mm": wf,
        }
        return make_design(
            name=f"slot_{f:g}GHz",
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
        return float(design.spec.freq_ghz * p["slot_l_nominal_mm"] / p["slot_l_mm"])
