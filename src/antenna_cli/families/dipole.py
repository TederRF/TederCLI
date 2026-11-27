"""Microstrip-fed antipodal dipole and bowtie.

Topology: the microstrip feed runs on top over a ground strip on the bottom; the ground
narrows to a parallel strip (the balun), and the two arms leave on opposite layers.
This keeps the single edge port (feed on top, ground on bottom) the HFSS engine uses.
"""

from __future__ import annotations

import math
from typing import ClassVar

from shapely.geometry import Polygon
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


def balun_length_mm(substrate: Substrate, freq_ghz: float, feed_w: float) -> float:
    """Quarter guided wavelength of the feed line: the ground-to-parallel-strip transition."""
    eeff = eq.microstrip_eeff(substrate.er, feed_w, substrate.h_mm)
    return float(eq.wavelength_mm(freq_ghz) / math.sqrt(eeff) / 4)


class _Antipodal(Family):
    feed_id: ClassVar[str] = "microstrip-line"
    ARM_K: ClassVar[float] = 0.24  # arm length / (lambda0 / sqrt(eeff))
    FLARE_DEG: ClassVar[float] = 0.0  # 0 = straight strip arms (dipole); > 0 = bowtie

    def arm(
        self, xc: float, y_mid: float, arm_len: float, arm_w: float, wf: float, sign: int
    ) -> Polygon:
        if self.FLARE_DEG <= 0:
            x0, x1 = (xc - wf / 2, xc + arm_len) if sign > 0 else (xc - arm_len, xc + wf / 2)
            return rect(x0, y_mid - arm_w / 2, x1, y_mid + arm_w / 2)
        half = arm_len * math.tan(math.radians(self.FLARE_DEG / 2))
        x_root, x_tip = xc - sign * wf / 2, xc + sign * arm_len
        return Polygon(
            [
                (x_root, y_mid - wf / 2),
                (x_tip, y_mid - half),
                (x_tip, y_mid + half),
                (x_root, y_mid + wf / 2),
            ]
        ).buffer(0)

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
        la0 = self.ARM_K * eq.wavelength_mm(f) / math.sqrt(eq.printed_eeff(er))
        la = la0 * scale
        wf = feed_width_mm(substrate)
        arm_w = max(wf, 1.5)
        lb0 = balun_length_mm(substrate, f, wf)
        lb = max(FEED_MIN_LENGTH_MM, lb0 * min(max(match, 0.5), 2.0))
        flare_half = (
            la * math.tan(math.radians(self.FLARE_DEG / 2)) if self.FLARE_DEG > 0 else arm_w / 2
        )
        y_mid = lb + 2 * wf + flare_half
        m = inset_margin_mm(substrate, f)
        board = board_or_error(spec, 2 * la + 2 * m, y_mid + flare_half + m, self.id)
        xc = board[0] / 2
        ground_w = min(board[0], max(4 * wf, 0.5 * la))
        top = unary_union(
            [
                rect(xc - wf / 2, 0.0, xc + wf / 2, y_mid + wf / 2),
                self.arm(xc, y_mid, la, arm_w, wf, +1),
            ]
        )
        bottom = unary_union(
            [
                rect(xc - ground_w / 2, 0.0, xc + ground_w / 2, lb),
                rect(xc - wf / 2, lb - 0.02, xc + wf / 2, y_mid + wf / 2),
                self.arm(xc, y_mid, la, arm_w, wf, -1),
            ]
        )
        return make_design(
            name=f"{self.id.replace('-', '_')}_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=top,
            bottom=bottom,
            feed_x=xc,
            feed_w=wf,
            params={
                "scale": scale,
                "match": match,
                "arm_l_mm": la,
                "arm_l_nominal_mm": la0,
                "arm_w_mm": arm_w,
                "balun_l_mm": lb,
                "feed_w_mm": wf,
                "flare_deg": self.FLARE_DEG,
            },
            notes=[
                *notes,
                "antipodal arms with a microstrip-to-parallel-strip balun; arm length is a starting estimate",
            ],
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["arm_l_nominal_mm"] / p["arm_l_mm"])


class AntipodalDipole(_Antipodal):
    id: ClassVar[str] = "dipole-printed"
    type_id: ClassVar[str] = "dipole-printed"


class AntipodalBowtie(_Antipodal):
    id: ClassVar[str] = "bowtie"
    type_id: ClassVar[str] = "bowtie"
    ARM_K: ClassVar[float] = 0.21  # wide arms resonate lower than a thin dipole
    FLARE_DEG: ClassVar[float] = 60.0
