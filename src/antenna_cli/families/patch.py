"""Rectangular, circular, shorted, U-slot and triangular microstrip patch families."""

from __future__ import annotations

from typing import ClassVar

from shapely.geometry import Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..geometry import rect
from ..schemas import FAB_RULES, Design, Spec, Substrate, Via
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
VIA_DRILL_MM = 0.6
# drill/2 (0.3) + annular ring (0.15 mm, see drc.ANNULAR_RING_MM) + headroom, so the via
# pad sits fully inside the patch copper rather than merely inside its bounding rectangle.
VIA_PAD_MARGIN_MM = 0.3 + 0.15 + 0.15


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


class ShortedPatch(Family):
    """Quarter-wave shorted rectangular patch: one radiating (open) edge, one edge grounded
    through a via wall. Half the length of an unshorted patch at the same frequency, at the
    cost of a broader beam and higher cross-polarization (Balanis ch. 14, PIFA limit).
    """

    id: ClassVar[str] = "patch-shorted"
    type_id: ClassVar[str] = "patch-shorted"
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
        notes.append(
            "feed inset uses the quarter-wave-cavity cos^2(pi*y/2L) impedance model as a "
            "starting heuristic (R_edge itself is the unshorted-patch estimate); tune with HFSS"
        )
        w = eq.patch_width_mm(f, er)
        l0 = eq.shorted_patch_length_mm(f, er, w, h)
        length = l0 * scale
        wf = feed_width_mm(substrate)
        r_edge = eq.patch_edge_resistance(f, er, w, h)
        y0_nom = eq.shorted_patch_inset_depth_mm(length, r_edge)
        # Leave room between the inset and the shorting via wall at the far edge.
        y0_cap = length - 2 * VIA_PAD_MARGIN_MM
        y0 = min(max(y0_nom * match, 0.0), max(y0_cap, 0.0))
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
        # Shorting wall: a row of plated vias along the far edge, joining top copper to the
        # full ground below. Spaced to fit inside the patch with room for the annular ring.
        y_short = lf + length - VIA_PAD_MARGIN_MM
        usable = max(w - 2 * VIA_PAD_MARGIN_MM, 0.0)
        pitch = max(4 * VIA_PAD_MARGIN_MM, usable / 8)
        n_vias = min(9, max(3, int(usable // pitch) + 1))
        xs = (
            [xc]
            if n_vias == 1
            else [xc - usable / 2 + k * usable / (n_vias - 1) for k in range(n_vias)]
        )
        vias = [Via(x_mm=x, y_mm=y_short, drill_mm=VIA_DRILL_MM) for x in xs]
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
            "short_vias": n_vias,
        }
        return make_design(
            name=f"patch_shorted_{f:g}GHz",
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
            vias=vias,
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return eq.shorted_patch_resonant_freq_ghz(
            p["patch_l_mm"], design.substrate.er, p["patch_w_mm"], design.substrate.h_mm
        )


class USlotPatch(Family):
    """Rectangular patch with a U-shaped slot opening toward the feed: a second, nearby
    resonance that merges with the patch's own mode into one broader -10 dB band (Huynh and
    Lee, "Single-layer single-patch wideband microstrip antenna", Electron. Lett. 31(16),
    1995; dimensions below are literature-typical starting fractions of W and L, not an
    exact synthesis, and the HFSS tuning loop is expected to adjust them).
    """

    id: ClassVar[str] = "patch-u-slot"
    type_id: ClassVar[str] = "patch-u-slot"
    feed_id: ClassVar[str] = "microstrip-inset"

    ARM_LEN_FRAC = 0.45  # vertical arm length / L
    ARM_W_FRAC = 0.06  # arm width / W
    GAP_FRAC = 0.5  # inner gap between arms / W
    OFFSET_FRAC = 0.12  # slot opening set back from the feed edge / L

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
        notes.append(
            "U-slot dimensions are literature-typical starting fractions of the patch size "
            "(Huynh and Lee 1995); the second resonance position needs HFSS tuning"
        )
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
        min_trace = FAB_RULES[spec.fab_class][0]
        board = board_or_error(spec, w + 2 * m, lf + length + m, self.id)
        xc = board[0] / 2
        patch = rect(xc - w / 2, lf, xc + w / 2, lf + length)
        if y0 > 0:
            patch = patch.difference(rect(xc - wf / 2 - gap, lf - 1e-3, xc + wf / 2 + gap, lf + y0))
        arm_len = max(self.ARM_LEN_FRAC * length, 2 * min_trace)
        arm_w = max(self.ARM_W_FRAC * w, min_trace)
        inner_gap = max(self.GAP_FRAC * w, 2 * min_trace)
        offset = max(self.OFFSET_FRAC * length, min_trace)
        y_open = lf + offset
        y_top = min(y_open + arm_len, lf + length - min_trace)
        left = rect(xc - inner_gap / 2 - arm_w, y_open, xc - inner_gap / 2, y_top)
        right = rect(xc + inner_gap / 2, y_open, xc + inner_gap / 2 + arm_w, y_top)
        bridge = rect(xc - inner_gap / 2 - arm_w, y_top - arm_w, xc + inner_gap / 2 + arm_w, y_top)
        u_slot = unary_union([left, right, bridge])
        patch = patch.difference(u_slot)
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
            "slot_arm_len_mm": arm_len,
            "slot_arm_w_mm": arm_w,
            "slot_inner_gap_mm": inner_gap,
            "slot_offset_mm": offset,
        }
        return make_design(
            name=f"patch_u_slot_{f:g}GHz",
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


class EShapedPatch(Family):
    supported: ClassVar[bool] = False  # removed from the supported catalogue
    """Rectangular patch with two parallel slots cut from the far edge, splitting it into
    three fingers (an "E" shape): the longer current path along the outer fingers adds a
    second, nearby resonance that widens the overall -10 dB band (Yang, Zhang, Ye,
    Rahmat-Samii, "A novel E-shaped patch for wideband applications", IEEE TAP 49(7), 2001,
    doi:10.1109/8.933489; dimensions below are literature-typical starting fractions of W
    and L, and the HFSS tuning loop is expected to adjust them).
    """

    id: ClassVar[str] = "patch-e-shaped"
    type_id: ClassVar[str] = "patch-e-shaped"
    feed_id: ClassVar[str] = "microstrip-inset"

    SLOT_DEPTH_FRAC = 0.6  # slot depth from the far edge / L
    SLOT_W_FRAC = 0.08  # each slot width / W
    SLOT_SEP_FRAC = 0.35  # separation between the two slots (centre finger width) / W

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
        notes.append(
            "E-slot dimensions are literature-typical starting fractions of the patch size "
            "(Yang et al. 2001); the second resonance position needs HFSS tuning"
        )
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
        min_trace = FAB_RULES[spec.fab_class][0]
        board = board_or_error(spec, w + 2 * m, lf + length + m, self.id)
        xc = board[0] / 2
        patch = rect(xc - w / 2, lf, xc + w / 2, lf + length)
        if y0 > 0:
            patch = patch.difference(rect(xc - wf / 2 - gap, lf - 1e-3, xc + wf / 2 + gap, lf + y0))
        slot_depth = min(max(self.SLOT_DEPTH_FRAC * length, 2 * min_trace), length - min_trace)
        slot_w = max(self.SLOT_W_FRAC * w, min_trace)
        slot_sep = max(self.SLOT_SEP_FRAC * w, 2 * min_trace)
        y_far = lf + length
        y_cut = y_far - slot_depth
        left_slot = rect(xc - slot_sep / 2 - slot_w, y_cut, xc - slot_sep / 2, y_far + 1e-3)
        right_slot = rect(xc + slot_sep / 2, y_cut, xc + slot_sep / 2 + slot_w, y_far + 1e-3)
        patch = patch.difference(unary_union([left_slot, right_slot]))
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
            "slot_depth_mm": slot_depth,
            "slot_w_mm": slot_w,
            "slot_sep_mm": slot_sep,
        }
        return make_design(
            name=f"patch_e_shaped_{f:g}GHz",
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


class TriangularPatch(Family):
    supported: ClassVar[bool] = False  # removed from the supported catalogue
    """Equilateral triangular microstrip patch: the dominant TM10 mode, smaller than a
    rectangular patch of the same thickness class (Garg, Bhartia, Bahl, Ittipiboon,
    *Microstrip Antenna Design Handbook*, ch. 3).
    """

    id: ClassVar[str] = "patch-triangular"
    type_id: ClassVar[str] = "patch-triangular"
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
        notes.append(
            "triangular patch side ignores the rectangular-patch fringing correction; "
            "commonly resonates a few percent low, refine with HFSS"
        )
        a0 = eq.triangular_patch_side_mm(f, er)
        a = a0 * scale
        tri_h = a * 3**0.5 / 2
        wf = feed_width_mm(substrate)
        r_edge = eq.patch_edge_resistance(f, er, a, h)
        y0_nom = eq.inset_depth_mm(tri_h, r_edge)
        y0 = min(max(y0_nom * match, 0.0), 0.4 * tri_h)
        gap = _notch_gap(spec, wf)
        lf = max(FEED_MIN_LENGTH_MM, 3 * wf)
        m = inset_margin_mm(substrate, f)
        board = board_or_error(spec, a + 2 * m, lf + tri_h + m, self.id)
        xc = board[0] / 2
        tri = Polygon([(xc - a / 2, lf), (xc + a / 2, lf), (xc, lf + tri_h)])
        if y0 > 0:
            tri = tri.difference(rect(xc - wf / 2 - gap, lf - 1e-3, xc + wf / 2 + gap, lf + y0))
        feed = rect(xc - wf / 2, 0.0, xc + wf / 2, lf + y0 + FEED_OVERLAP_MM)
        top = unary_union([tri, feed])
        params = {
            "scale": scale,
            "match": match,
            "side_mm": a,
            "side_nominal_mm": a0,
            "height_mm": tri_h,
            "feed_w_mm": wf,
            "feed_l_mm": lf,
            "inset_depth_mm": y0,
            "inset_gap_mm": gap,
            "edge_resistance_ohm": r_edge,
        }
        return make_design(
            name=f"patch_triangular_{f:g}GHz",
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
        return float(design.spec.freq_ghz * p["side_nominal_mm"] / p["side_mm"])
