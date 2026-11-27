"""Rectangular (inset-fed) and circular microstrip patch families."""

from __future__ import annotations

from typing import ClassVar

from shapely.geometry import Point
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

FEED_OVERLAP_MM = 0.02


def _notch_gap(spec: Spec, wf: float) -> float:
    return max(0.5, wf / 4, FAB_RULES[spec.fab_class][1])


class RectPatch(Family):
    id: ClassVar[str] = "patch-rect"
    type_id: ClassVar[str] = "patch-rect"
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
        w = eq.patch_width_mm(f, er)
        l0 = eq.patch_length_mm(f, er, w, h)
        length = l0 * scale
        wf = feed_width_mm(substrate)
        r_edge = eq.patch_edge_resistance(f, er, w, h)
        y0_nom = eq.inset_depth_mm(l0, r_edge)
        y0 = min(max(y0_nom * match, 0.0), 0.45 * length)
        gap = _notch_gap(spec, wf)
        lf = max(FEED_MIN_LENGTH_MM, 3 * wf)
        m = inset_margin_mm(substrate, f)
        board = board_or_error(spec, w + 2 * m, lf + length + m, self.id)
        xc = board[0] / 2
        patch = rect(xc - w / 2, lf, xc + w / 2, lf + length)
        if y0 > 0:
            patch = patch.difference(rect(xc - wf / 2 - gap, lf - 1e-3, xc + wf / 2 + gap, lf + y0))
        feed = rect(xc - wf / 2, 0.0, xc + wf / 2, lf + y0 + FEED_OVERLAP_MM)
        top = unary_union([patch, feed])
        params = {
            "scale": scale,
            "match": match,
            "patch_w_mm": w,
            "patch_l_mm": length,
            "patch_l_nominal_mm": l0,
            "feed_w_mm": wf,
            "feed_l_mm": lf,
            "inset_depth_mm": y0,
            "inset_gap_mm": gap,
            "edge_resistance_ohm": r_edge,
            "eeff": eq.patch_eeff(er, w, h),
        }
        return make_design(
            name=f"patch_rect_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=top,
            bottom=full_ground(board),
            feed_x=xc,
            feed_w=wf,
            params=params,
            notes=notes,
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return eq.patch_resonant_freq_ghz(
            p["patch_l_mm"], design.substrate.er, p["patch_w_mm"], design.substrate.h_mm
        )


class CircularPatch(Family):
    id: ClassVar[str] = "patch-circular"
    type_id: ClassVar[str] = "patch-circular"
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
        notes.append("circular patch inset depth is a starting heuristic; tune with HFSS")
        a0 = eq.circular_patch_radius_mm(f, er, h)
        a = a0 * scale
        wf = feed_width_mm(substrate)
        gap = _notch_gap(spec, wf)
        lf = max(FEED_MIN_LENGTH_MM, 3 * wf)
        y0 = min(max(0.25 * a0 * match, 0.0), 0.9 * a)
        m = inset_margin_mm(substrate, f)
        board = board_or_error(spec, 2 * a + 2 * m, lf + 2 * a + m, self.id)
        xc = board[0] / 2
        disc = Point(xc, lf + a).buffer(a, quad_segs=32)
        if y0 > 0:
            disc = disc.difference(rect(xc - wf / 2 - gap, lf - 1e-3, xc + wf / 2 + gap, lf + y0))
        feed = rect(xc - wf / 2, 0.0, xc + wf / 2, lf + y0 + FEED_OVERLAP_MM)
        top = unary_union([disc, feed])
        params = {
            "scale": scale,
            "match": match,
            "radius_mm": a,
            "radius_nominal_mm": a0,
            "feed_w_mm": wf,
            "feed_l_mm": lf,
            "inset_depth_mm": y0,
            "inset_gap_mm": gap,
        }
        return make_design(
            name=f"patch_circular_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=top,
            bottom=full_ground(board),
            feed_x=xc,
            feed_w=wf,
            params=params,
            notes=notes,
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["radius_nominal_mm"] / p["radius_mm"])
