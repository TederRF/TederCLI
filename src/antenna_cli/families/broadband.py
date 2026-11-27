"""Wideband and multiband printed families: disc monopole (UWB), antipodal Vivaldi, Sierpinski gasket."""

from __future__ import annotations

import math
from typing import ClassVar

from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..geometry import from_models, rect, to_models
from ..image import clean_polygon
from ..schemas import FAB_RULES, Design, Spec, Substrate
from ..synth import equations as eq
from .base import (
    FEED_MIN_LENGTH_MM,
    Family,
    board_or_error,
    feed_width_mm,
    inset_margin_mm,
    make_design,
)
from .monopole import ground_length_mm

DISC_GAP_MM = 1.0
FEED_OVERLAP_MM = 0.5


class DiscMonopole(Family):
    """Printed circular-disc monopole with a partial ground: an ultra-wideband radiator.

    `spec.freq_ghz` is the lower band edge (match mode `lower_edge`).
    """

    id: ClassVar[str] = "monopole-disc-uwb"
    type_id: ClassVar[str] = "monopole-disc-uwb"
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
        a0 = eq.disc_monopole_radius_mm(f, er, DISC_GAP_MM)
        a = a0 * scale
        wf = feed_width_mm(substrate)
        lg = ground_length_mm(f, match)
        m = inset_margin_mm(substrate, f)
        y_disc = lg + DISC_GAP_MM
        board = board_or_error(
            spec, max(2 * a + 2 * m, 0.3 * eq.wavelength_mm(f)), y_disc + 2 * a + m, self.id
        )
        xc = board[0] / 2
        disc = Point(xc, y_disc + a).buffer(a, quad_segs=24)
        feed = rect(xc - wf / 2, 0.0, xc + wf / 2, y_disc + FEED_OVERLAP_MM)
        return make_design(
            name=f"disc_uwb_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=unary_union([disc, feed]),
            bottom=rect(0.0, 0.0, board[0], lg),
            feed_x=xc,
            feed_w=wf,
            params={
                "scale": scale,
                "match": match,
                "radius_mm": a,
                "radius_nominal_mm": a0,
                "feed_w_mm": wf,
                "ground_l_mm": lg,
                "gap_mm": DISC_GAP_MM,
            },
            notes=[
                *notes,
                "freq is the lower -10 dB band edge (Agrawal-Kumar-Ray formula, empirical k)",
            ],
            match_mode="lower_edge",
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["radius_nominal_mm"] / p["radius_mm"])


class NotchedDiscMonopole(DiscMonopole):
    """Disc monopole with a band-notch slot rejecting the 5.15-5.85 GHz WLAN band.

    An arc-shaped slot near the top of the disc (opposite the feed), one half-guided-
    wavelength long at the notch frequency, is the standard UWB band-notch technique (e.g.
    Abbas, Hussain, Lee, Park, Kim, "Triple Rectangular Notch UWB Antenna Using EBG and
    SRR", IEEE Access, 2021, doi:10.1109/ACCESS.2020.3047401, uses the same half-wavelength
    sizing rule for a different slot shape). The notch is fixed at 5.5 GHz; it is only
    meaningful when the requested band brackets that frequency.
    """

    id: ClassVar[str] = "monopole-disc-uwb-notched"
    type_id: ClassVar[str] = "monopole-disc-uwb-notched"

    NOTCH_GHZ = 5.5
    SLOT_WIDTH_MM = 0.6
    MAX_SWEEP_RAD = 2.5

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
        base = super().build(
            spec,
            substrate,
            outline=outline,
            scale=scale,
            match=match,
            simplify_factor=simplify_factor,
        )
        a = base.params["radius_mm"]
        xc = base.board_mm[0] / 2
        y_center = base.params["ground_l_mm"] + base.params["gap_mm"] + a
        eeff = eq.printed_eeff(substrate.er)
        slot_len = eq.wavelength_mm(self.NOTCH_GHZ) / (2 * eeff**0.5)
        r_notch = max(2 * self.SLOT_WIDTH_MM, min(0.6 * a, a - 2 * self.SLOT_WIDTH_MM))
        theta = min(slot_len / r_notch, self.MAX_SWEEP_RAD)
        n = 24
        # Arc centred on the top of the disc (angle 0 = straight up, away from the feed at
        # the bottom), so the slit never meets the feed-to-disc junction or the outer rim.
        pts = [
            (
                xc + r_notch * math.sin(-theta / 2 + k * theta / (n - 1)),
                y_center + r_notch * math.cos(-theta / 2 + k * theta / (n - 1)),
            )
            for k in range(n)
        ]
        slot = LineString(pts).buffer(self.SLOT_WIDTH_MM / 2, cap_style="flat")
        top = from_models(base.layers["top"]).difference(slot)
        return base.model_copy(
            update={
                "name": f"disc_uwb_notched_{spec.freq_ghz:g}GHz",
                "family": self.id,
                "layers": {**base.layers, "top": to_models(top)},
                "notes": [
                    *base.notes,
                    f"{self.NOTCH_GHZ:g} GHz WLAN band-notch slot, "
                    f"{slot_len:.1f} mm long, {math.degrees(theta):.0f} deg arc",
                ],
                "params": {
                    **base.params,
                    "notch_ghz": self.NOTCH_GHZ,
                    "notch_slot_len_mm": slot_len,
                    "notch_slot_w_mm": self.SLOT_WIDTH_MM,
                    "notch_radius_mm": r_notch,
                },
            }
        )


def _vivaldi_arm(
    xc: float,
    y0: float,
    length: float,
    aperture: float,
    wf: float,
    rate: float,
    sign: int,
    n: int = 40,
) -> Polygon:
    """One antipodal Vivaldi arm: an exponential inner flare and a sine outer edge.

    At y0 the arm covers the feed strip [-wf/2, +wf/2]; at y0 + length the inner edge reaches
    aperture/2 and the tip is wf/2 wide. `sign` +1 flares to +x (top), -1 to -x (bottom).
    """
    ts = [k / n for k in range(n + 1)]
    expo = [(math.exp(rate * t) - 1) / (math.exp(rate) - 1) for t in ts]
    inner = [
        (-wf / 2 + (aperture / 2 + wf / 2) * e, y0 + length * t)
        for e, t in zip(expo, ts, strict=True)
    ]
    outer = [(wf / 2 + (aperture / 2) * math.sin(math.pi * t / 2), y0 + length * t) for t in ts]
    pts = inner + outer[::-1]
    return Polygon([(xc + sign * x, y) for x, y in pts]).buffer(0)


class AntipodalVivaldi(Family):
    """Antipodal Vivaldi: microstrip-fed, flares on opposite layers. Endfire, very wideband.

    `spec.freq_ghz` is the lowest frequency (match mode `lower_edge`).
    """

    id: ClassVar[str] = "vivaldi-antipodal"
    type_id: ClassVar[str] = "vivaldi-antipodal"
    feed_id: ClassVar[str] = "microstrip-line"

    RATE_NOMINAL = 4.0  # exponential taper rate (normalised); `match` scales it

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
        w0 = eq.vivaldi_aperture_mm(f, er)
        w_ap = w0 * scale
        length = w_ap
        wf = feed_width_mm(substrate)
        y0 = max(FEED_MIN_LENGTH_MM, 3 * wf)
        m = inset_margin_mm(substrate, f)
        rate = min(max(self.RATE_NOMINAL * match, 1.0), 8.0)
        board = board_or_error(spec, w_ap + wf + 2 * m, y0 + length + m, self.id)
        xc = board[0] / 2
        ground_w = min(board[0], max(w_ap / 2, 4 * wf))
        top = unary_union(
            [
                rect(xc - wf / 2, 0.0, xc + wf / 2, y0 + 0.02),
                _vivaldi_arm(xc, y0, length, w_ap, wf, rate, +1),
            ]
        )
        bottom = unary_union(
            [
                rect(xc - ground_w / 2, 0.0, xc + ground_w / 2, y0 + 0.02),
                _vivaldi_arm(xc, y0, length, w_ap, wf, rate, -1),
            ]
        )
        top, _ = clean_polygon(top, spec.fab_class)
        bottom, _ = clean_polygon(bottom, spec.fab_class)
        return make_design(
            name=f"vivaldi_{f:g}GHz",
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
                "aperture_mm": w_ap,
                "aperture_nominal_mm": w0,
                "length_mm": length,
                "taper_rate": rate,
                "feed_w_mm": wf,
            },
            notes=[
                *notes,
                "freq is the lowest frequency; aperture ~ lambda/2 there. Endfire pattern.",
            ],
            match_mode="lower_edge",
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["aperture_nominal_mm"] / p["aperture_mm"])


def sierpinski(apex: tuple[float, float], height: float, iterations: int) -> list[Polygon]:
    """Kept triangles of a Sierpinski gasket with its apex pointing down at `apex`."""
    half_w = height * math.tan(math.radians(30))
    x, y = apex
    tris = [((x, y), (x - half_w, y + height), (x + half_w, y + height))]
    for _ in range(iterations):
        nxt = []
        for a, b, c in tris:
            ab = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            bc = ((b[0] + c[0]) / 2, (b[1] + c[1]) / 2)
            ca = ((c[0] + a[0]) / 2, (c[1] + a[1]) / 2)
            nxt += [(a, ab, ca), (ab, b, bc), (ca, bc, c)]
        tris = nxt
    return [Polygon(t) for t in tris]


class SierpinskiMonopole(Family):
    """Sierpinski-gasket fractal monopole on a partial ground: multiband, bands spaced by 2x.

    `spec.freq_ghz` is placed on band n = 1; higher bands follow near 2f, 4f, ...
    """

    id: ClassVar[str] = "fractal-sierpinski"
    type_id: ClassVar[str] = "fractal-sierpinski"
    feed_id: ClassVar[str] = "microstrip-line"

    ITERATIONS = 3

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
        hg0 = eq.sierpinski_height_mm(f, er, band=1)
        hg = hg0 * scale
        wf = feed_width_mm(substrate)
        lg = ground_length_mm(f, match)
        m = inset_margin_mm(substrate, f)
        y_apex = lg + DISC_GAP_MM
        half_w = hg * math.tan(math.radians(30))
        board = board_or_error(
            spec, max(2 * half_w + 2 * m, 0.3 * eq.wavelength_mm(f)), y_apex + hg + m, self.id
        )
        xc = board[0] / 2
        min_trace = FAB_RULES[spec.fab_class][0]
        # Kept triangles touch only at vertices; a small buffer gives each joint a neck wider
        # than the minimum trace so the copper is one manufacturable piece.
        tris = [
            t.buffer(min_trace, join_style="mitre")
            for t in sierpinski((xc, y_apex), hg, self.ITERATIONS)
        ]
        gasket = unary_union(tris).intersection(
            Polygon([(xc, y_apex), (xc - half_w, y_apex + hg), (xc + half_w, y_apex + hg)]).buffer(
                min_trace
            )
        )
        feed = rect(xc - wf / 2, 0.0, xc + wf / 2, y_apex + 2 * wf)
        top, clean_report = clean_polygon(unary_union([gasket, feed]), spec.fab_class)
        return make_design(
            name=f"sierpinski_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=top,
            bottom=rect(0.0, 0.0, board[0], lg),
            feed_x=xc,
            feed_w=wf,
            params={
                "scale": scale,
                "match": match,
                "height_mm": hg,
                "height_nominal_mm": hg0,
                "iterations": self.ITERATIONS,
                "feed_w_mm": wf,
                "ground_l_mm": lg,
                "predicted_bands_ghz": [round(f * 2**k, 3) for k in range(self.ITERATIONS)],
                "clean": clean_report,
            },
            notes=[
                *notes,
                "freq is placed on band n=1 (Puente f_n ~ 0.26 c/h 2^n); further bands near 2f, 4f",
            ],
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["height_nominal_mm"] / p["height_mm"])
