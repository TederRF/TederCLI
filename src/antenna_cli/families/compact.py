"""Compact printed families: inverted-F antenna (with a shorting via) and meander-line monopole."""

from __future__ import annotations

from typing import ClassVar

from shapely.geometry import LineString
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..errors import invalid
from ..geometry import rect
from ..schemas import FAB_RULES, Design, Spec, Substrate, Via
from ..synth import equations as eq
from .base import (
    FEED_MIN_LENGTH_MM,
    Family,
    board_or_error,
    feed_width_mm,
    inset_margin_mm,
    make_design,
)
from .monopole import RADIATOR_GROUND_GAP_MM, ground_length_mm

VIA_DRILL_MM = 0.6


class PrintedIFA(Family):
    """Printed inverted-F antenna over a ground plane, shorted to it with a plated via.

    Arm length L plus height H ~ c / (4 f sqrt(eeff)); the feed-to-short spacing S sets the
    input impedance (`match` scales S).
    """

    id: ClassVar[str] = "ifa-printed"
    type_id: ClassVar[str] = "ifa-printed"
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
        height_override: float | None = None,
        ground_override: float | None = None,
        spacing_override: float | None = None,
    ) -> Design:
        er, h, f = substrate.er, substrate.h_mm, spec.freq_ghz
        notes = eq.check_substrate_thickness(h, f, er)
        total0 = eq.ifa_total_length_mm(f, er)
        total = total0 * scale
        wf = feed_width_mm(substrate)
        w = max(1.0, VIA_DRILL_MM + 0.4)
        height = max(3.0, 0.2 * total) if height_override is None else max(1.0, height_override)
        arm = max(1.0, total - height)
        min_gap = FAB_RULES[spec.fab_class][1]
        s_min = wf / 2 + w / 2 + 2 * min_gap
        s0 = max(s_min, 0.6 * height)
        s = min(max(s0 * match, s_min), arm - wf)
        if spacing_override is not None:
            s = min(max(spacing_override, s_min), max(s_min, arm - wf))
        lg = (
            max(FEED_MIN_LENGTH_MM, 0.12 * eq.wavelength_mm(f))
            if ground_override is None
            else max(1.0, ground_override)
        )
        m = inset_margin_mm(substrate, f)
        x_short = m + w / 2
        board = board_or_error(spec, x_short + arm + m, lg + height + w + m, self.id)
        x_feed = x_short + s
        y_arm = lg + height
        via_y = lg - 1.0
        top = unary_union(
            [
                rect(
                    x_feed - wf / 2, 0.0, x_feed + wf / 2, y_arm + w
                ),  # feed: microstrip, then the F's feed leg
                rect(x_short - w / 2, y_arm, x_short + arm, y_arm + w),  # radiating arm
                rect(
                    x_short - w / 2, via_y - w / 2, x_short + w / 2, y_arm + w
                ),  # shorting leg down to the via
            ]
        )
        return make_design(
            name=f"ifa_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=top,
            bottom=rect(0.0, 0.0, board[0], lg),
            feed_x=x_feed,
            feed_w=wf,
            params={
                "scale": scale,
                "match": match,
                "total_l_mm": total,
                "total_l_nominal_mm": total0,
                "arm_l_mm": arm,
                "height_mm": height,
                "feed_short_spacing_mm": s,
                "ground_l_mm": lg,
                "trace_w_mm": w,
            },
            notes=[
                *notes,
                "shorting via to ground; ground plane should be >= lambda/4 for full performance",
            ],
            vias=[Via(x_mm=x_short, y_mm=via_y, drill_mm=VIA_DRILL_MM)],
        )

    def param_bounds(self, design: Design) -> dict[str, tuple[float, float]]:
        total = float(design.params.get("total_l_mm", 20.0))
        return {
            "scale": (0.75, 1.25),
            "match": (0.5, 2.0),
            "height": (2.0, max(2.5, 0.6 * total)),
            "ground": (4.0, 18.0),
            "spacing": (2.0, 10.0),
        }

    def rebuild_params(self, design: Design, params: dict[str, float]) -> Design:
        bounds = self.param_bounds(design)
        unknown = set(params) - set(bounds)
        if unknown:
            raise invalid(
                f"{self.id} does not tune {sorted(unknown)}; tunable: {sorted(bounds)}",
                "PARAM_NOT_TUNABLE",
            )
        return self.build(
            design.spec,
            design.substrate,
            outline=self._outline(design),
            scale=params.get("scale", float(design.params.get("scale", 1.0))),
            match=params.get("match", float(design.params.get("match", 1.0))),
            simplify_factor=float(design.params.get("simplify_factor", 1.0)),
            height_override=params.get("height"),
            ground_override=params.get("ground"),
            spacing_override=params.get("spacing"),
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["total_l_nominal_mm"] / p["total_l_mm"])


def meander_path(
    x0: float, y0: float, total: float, width: float, pitch: float
) -> list[tuple[float, float]]:
    """Centre-line of a meander starting upward at (x0, y0) with exactly `total` length."""
    pts = [(x0, y0)]
    x, y, left = x0, y0, total
    direction = 1
    vertical = True
    while left > 1e-9:
        seg = pitch if vertical else width
        step = min(seg, left)
        if vertical:
            y += step
        else:
            x += direction * step
            direction = -direction
        pts.append((x, y))
        left -= step
        vertical = not vertical
    return pts


class MeanderMonopole(Family):
    """Meander-line monopole: a folded quarter-wave trace for a smaller footprint."""

    id: ClassVar[str] = "monopole-meander"
    type_id: ClassVar[str] = "monopole-meander"
    feed_id: ClassVar[str] = "microstrip-line"

    LENGTH_FACTOR = 1.25  # meandering lowers efficiency of each unit length; heuristic start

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
        total0 = self.LENGTH_FACTOR * eq.monopole_length_mm(f, er)
        total = total0 * scale
        wf = feed_width_mm(substrate)
        min_gap = FAB_RULES[spec.fab_class][1]
        w = max(0.8, 2 * FAB_RULES[spec.fab_class][0])
        pitch = 2 * w + max(2 * min_gap, w)
        span = max(4 * w, 0.06 * eq.wavelength_mm(f))
        lg = ground_length_mm(f, match)
        m = inset_margin_mm(substrate, f)
        y0 = lg + RADIATOR_GROUND_GAP_MM
        path = meander_path(0.0, 0.0, total, span, pitch)
        xs, ys = [p[0] for p in path], [p[1] for p in path]
        width_needed = max(xs) - min(xs) + w
        height_needed = max(ys) + w
        board = board_or_error(
            spec,
            max(width_needed + 2 * m, 0.3 * eq.wavelength_mm(f)),
            y0 + height_needed + m,
            self.id,
        )
        xc = board[0] / 2
        x0 = xc - (max(xs) + min(xs)) / 2 + 0.0
        trace = LineString([(x + x0, y + y0) for x, y in path]).buffer(
            w / 2, cap_style="flat", join_style="mitre"
        )
        feed = rect(x0 - wf / 2, 0.0, x0 + wf / 2, y0 + w)
        return make_design(
            name=f"meander_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=unary_union([trace, feed]),
            bottom=rect(0.0, 0.0, board[0], lg),
            feed_x=x0,
            feed_w=wf,
            params={
                "scale": scale,
                "match": match,
                "trace_l_mm": total,
                "trace_l_nominal_mm": total0,
                "trace_w_mm": w,
                "pitch_mm": pitch,
                "span_mm": span,
                "ground_l_mm": lg,
            },
            notes=[
                *notes,
                "meander total length is a heuristic start (1.25 x straight monopole); tune with HFSS",
            ],
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["trace_l_nominal_mm"] / p["trace_l_mm"])
