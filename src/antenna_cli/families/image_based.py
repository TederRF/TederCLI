"""Families that use a traced image outline as radiator, ground slot or ground cut."""

from __future__ import annotations

import math
from typing import ClassVar

from shapely.affinity import scale as affine_scale
from shapely.affinity import translate
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..errors import AntennaError, ExitCode, invalid
from ..geometry import rect, to_models
from ..image import clean_polygon, fit_to_extent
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
    outline_to_params,
)
from .monopole import RADIATOR_GROUND_GAP_MM, ground_length_mm
from .patch import RectPatch
from .slot import stub_length_mm

MAX_FEED_EXTENSION_FRACTION = 0.5


def _require_outline(outline: BaseGeometry | None, family: str) -> BaseGeometry:
    if outline is None or outline.is_empty:
        raise invalid(f"{family} needs an image outline (use --image)", "OUTLINE_REQUIRED")
    return outline


def _single_polygon(g: BaseGeometry) -> Polygon:
    if isinstance(g, Polygon):
        return g
    if isinstance(g, MultiPolygon):
        return max(g.geoms, key=lambda p: p.area)
    raise invalid("outline is not an area", "NO_SHAPE")


def _lowest_x(g: BaseGeometry) -> float:
    """x of the lowest point (mean x when the bottom is flat)."""
    poly = _single_polygon(g)
    coords = list(poly.exterior.coords)
    ymin = min(y for _, y in coords)
    xs = [x for x, y in coords if y <= ymin + 1e-6]
    return float(sum(xs) / len(xs))


class ImageRadiator(Family):
    """Image outline as a printed-monopole radiator on a partial ground."""

    id: ClassVar[str] = "image-radiator"
    type_id: ClassVar[str] = "image-radiator"
    feed_id: ClassVar[str] = "microstrip-line"
    needs_outline: ClassVar[bool] = True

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
        raw = _require_outline(outline, self.id)
        er, h, f = substrate.er, substrate.h_mm, spec.freq_ghz
        notes = eq.check_substrate_thickness(h, f, er)
        notes.append("image radiator resonance is not closed-form; tune with HFSS")
        lm0 = eq.monopole_length_mm(f, er)
        wf = feed_width_mm(substrate)
        lg = ground_length_mm(f, match)
        m = inset_margin_mm(substrate, f)
        y_start = lg + RADIATOR_GROUND_GAP_MM

        # Scale so the outline height along the feed axis is the electrical length.
        target_h = lm0 * scale
        minx, miny, maxx, maxy = raw.bounds
        aspect_w = (maxx - minx) / (maxy - miny)
        max_w = (spec.size_mm[0] if spec.size_mm else math.inf) - 2 * m
        if aspect_w * target_h > max_w:
            target_h = max_w / aspect_w
            notes.append("outline width limited by the size limit; resonance may sit high")
        unit = fit_to_extent(raw, 1.0)
        ub = unit.bounds
        factor = target_h / (ub[3] - ub[1])
        g = affine_scale(unit, xfact=factor, yfact=factor, origin=(0, 0))
        g, clean_report = clean_polygon(g, spec.fab_class, simplify_factor=simplify_factor)
        gb = g.bounds
        width, height = gb[2] - gb[0], gb[3] - gb[1]

        board = board_or_error(
            spec, max(width + 2 * m, 0.3 * eq.wavelength_mm(f)), y_start + height + m, self.id
        )
        xc = board[0] / 2
        g = translate(g, xc - _lowest_x(g), y_start - gb[1])
        feed_top = self._attach_feed(g, xc, wf, y_start)
        feed = rect(xc - wf / 2, 0.0, xc + wf / 2, feed_top)
        top = unary_union([g, feed])
        if isinstance(top, MultiPolygon):
            raise AntennaError(
                "image radiator and feed did not merge into one conductor",
                code=ExitCode.DRC_VIOLATION,
                subcode="FEED_ATTACH_FAILED",
            )
        # The joint between feed and outline can create sub-minimum notches; clean again.
        top, _ = clean_polygon(top, spec.fab_class, simplify_factor=1.0)
        if isinstance(top, MultiPolygon):
            raise AntennaError(
                "image radiator and feed did not merge into one conductor",
                code=ExitCode.DRC_VIOLATION,
                subcode="FEED_ATTACH_FAILED",
            )
        params = {
            "scale": scale,
            "match": match,
            "simplify_factor": simplify_factor,
            "outline": outline_to_params(raw),
            "radiator_h_mm": height,
            "radiator_w_mm": width,
            "radiator_h_nominal_mm": lm0,
            "feed_w_mm": wf,
            "ground_l_mm": lg,
            "clean": clean_report,
        }
        return make_design(
            name=f"image_radiator_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=top,
            bottom=rect(0.0, 0.0, board[0], lg),
            feed_x=xc,
            feed_w=wf,
            params=params,
            notes=notes,
        )

    @staticmethod
    def _attach_feed(outline: BaseGeometry, xc: float, wf: float, y_start: float) -> float:
        """Raise the feed top until it overlaps the outline by a usable area."""
        height = outline.bounds[3] - outline.bounds[1]
        need = 0.5 * wf * min(wf, 2.0)
        y_top = y_start
        step = max(wf / 8, 0.05)
        while y_top <= y_start + MAX_FEED_EXTENSION_FRACTION * height:
            strip = rect(xc - wf / 2, y_start - 0.5, xc + wf / 2, y_top)
            if strip.intersection(outline).area >= need:
                return y_top + 0.02
            y_top += step
        raise AntennaError(
            "could not attach a feed line to the outline's lowest point; "
            "try a simpler outline or a different orientation",
            code=ExitCode.DRC_VIOLATION,
            subcode="FEED_ATTACH_FAILED",
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["radiator_h_nominal_mm"] / p["radiator_h_mm"])


class ImageSlot(Family):
    """Image outline cut out of a full ground plane and fed by a microstrip line."""

    id: ClassVar[str] = "image-slot"
    type_id: ClassVar[str] = "image-slot"
    feed_id: ClassVar[str] = "microstrip-line"
    needs_outline: ClassVar[bool] = True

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
        raw = _require_outline(outline, self.id)
        er, h, f = substrate.er, substrate.h_mm, spec.freq_ghz
        notes = eq.check_substrate_thickness(h, f, er)
        notes.append("image slot resonance is not closed-form; tune with HFSS")
        ls0 = eq.slot_length_mm(f, er)
        wf = feed_width_mm(substrate)
        lf = max(FEED_MIN_LENGTH_MM, 3 * wf)
        m = inset_margin_mm(substrate, f)
        g = fit_to_extent(raw, ls0 * scale)
        g, clean_report = clean_polygon(g, spec.fab_class, simplify_factor=simplify_factor)
        gb = g.bounds
        width, height = gb[2] - gb[0], gb[3] - gb[1]
        stub = stub_length_mm(substrate, f, wf) * match
        ys = lf + height / 2
        board = board_or_error(spec, width + 2 * m, ys + max(stub, height / 2) + m, self.id)
        xc = board[0] / 2
        stub = min(stub, board[1] - m - ys)
        g = translate(g, xc - (gb[0] + gb[2]) / 2, ys - (gb[1] + gb[3]) / 2)
        feed = rect(xc - wf / 2, 0.0, xc + wf / 2, ys + stub)
        bottom = full_ground(board).difference(g)
        params = {
            "scale": scale,
            "match": match,
            "simplify_factor": simplify_factor,
            "outline": outline_to_params(raw),
            "slot_extent_mm": max(width, height),
            "slot_extent_nominal_mm": ls0,
            "feed_w_mm": wf,
            "stub_mm": stub,
            "clean": clean_report,
        }
        return make_design(
            name=f"image_slot_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=feed,
            bottom=bottom,
            feed_x=xc,
            feed_w=wf,
            params=params,
            notes=notes,
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["slot_extent_nominal_mm"] / p["slot_extent_mm"])


class ImageGroundCut(Family):
    """Rectangular inset patch with the image outline cut out of the ground plane."""

    id: ClassVar[str] = "image-ground-cut"
    type_id: ClassVar[str] = "image-ground-cut"
    feed_id: ClassVar[str] = "microstrip-inset"
    needs_outline: ClassVar[bool] = True

    CUT_FRACTION = 0.5  # cut extent as a fraction of the shorter patch side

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
        raw = _require_outline(outline, self.id)
        base = RectPatch().build(spec, substrate, scale=scale, match=match)
        p = base.params
        extent = self.CUT_FRACTION * min(p["patch_w_mm"], p["patch_l_mm"])
        g = fit_to_extent(raw, extent)
        g, clean_report = clean_polygon(g, spec.fab_class, simplify_factor=simplify_factor)
        gb = g.bounds
        xc = base.board_mm[0] / 2
        yc = p["feed_l_mm"] + p["patch_l_mm"] / 2
        g = translate(g, xc - (gb[0] + gb[2]) / 2, yc - (gb[1] + gb[3]) / 2)
        bottom = full_ground(base.board_mm).difference(g)
        notes = [
            *base.notes,
            "ground cut shifts resonance and may add a spurious dip; tune with HFSS",
        ]
        params = {
            **p,
            "simplify_factor": simplify_factor,
            "outline": outline_to_params(raw),
            "cut_extent_mm": extent,
            "clean": clean_report,
        }
        return base.model_copy(
            update={
                "family": self.id,
                "name": f"image_ground_cut_{spec.freq_ghz:g}GHz",
                "layers": {"top": base.layers["top"], "bottom": to_models(bottom)},
                "params": params,
                "notes": notes,
            }
        )

    def f0_model(self, design: Design) -> float:
        return RectPatch().f0_model(design)
