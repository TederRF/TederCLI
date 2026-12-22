"""Families that use a traced image outline as radiator, ground slot or ground cut."""

from __future__ import annotations

from typing import ClassVar

from shapely.affinity import rotate, translate
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..errors import invalid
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
from .patch import RectPatch
from .slot import stub_length_mm

MAX_FEED_EXTENSION_FRACTION = 0.5
#: Slots at least this long relative to their width behave as a single half-wave slot.
NARROW_SLOT_ASPECT = 3.0
#: Ground left around a slot, in free-space wavelengths (wide-slot designs use ~0.1).
SLOT_GROUND_MARGIN = 0.1
#: Largest feed offset from the slot centre, as a fraction of the slot half-width.
MAX_FEED_OFFSET = 0.6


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


class ImageSlot(Family):
    """Image outline cut out of a full ground plane and fed by a microstrip line.

    Feed geometry follows the microstrip-fed slot (as in the Ansys antenna toolkit's
    `SlotMicrostrip`): the line crosses the whole slot and ends in an open stub about
    lambda_g/4 past the slot's far edge, over ground. The outline is turned so its long
    axis is perpendicular to the feed. Outlines under 3:1 are wide slots: several modes
    share the aperture and the feed offset and stub width are the matching knobs
    (fork/wide tuning stubs in the wide-slot literature).
    """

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
        offset: float = 0.0,
        stub_w: float = 1.0,
    ) -> Design:
        raw = _require_outline(outline, self.id)
        er, h, f = substrate.er, substrate.h_mm, spec.freq_ghz
        notes = eq.check_substrate_thickness(h, f, er)
        notes.append("image slot resonance is not closed-form; tune with HFSS")
        ls0 = eq.slot_length_mm(f, er)
        wf = feed_width_mm(substrate)
        lf = max(FEED_MIN_LENGTH_MM, 3 * wf)
        g = fit_to_extent(raw, ls0 * scale)
        b0 = g.bounds
        rotated = (b0[3] - b0[1]) > (b0[2] - b0[0])
        if rotated:  # long axis perpendicular to the feed line
            g = rotate(g, 90, origin="centroid")
            notes.append("outline turned 90 degrees so its long axis crosses the feed")
        g, clean_report = clean_polygon(g, spec.fab_class, simplify_factor=simplify_factor)
        gb = g.bounds
        width, height = gb[2] - gb[0], gb[3] - gb[1]
        aspect = width / height if height > 0 else float("inf")
        slot_class = "narrow" if aspect >= NARROW_SLOT_ASPECT else "wide"
        if slot_class == "wide":
            notes.append(
                f"wide slot (aspect {aspect:.1f}:1): several modes share the aperture; "
                "the feed offset and stub width set the match"
            )
        beyond = stub_length_mm(substrate, f, wf) * match  # past the slot's far edge
        margin = max(inset_margin_mm(substrate, f), SLOT_GROUND_MARGIN * eq.wavelength_mm(f))
        y_bottom, y_top = lf, lf + height
        tip = y_top + beyond
        need_w, need_h = width + 2 * margin, tip + margin
        board_or_error(spec, need_w, need_h, self.id)
        board = (round(need_w, 3), round(need_h, 3))  # ground sized to the slot, not the limit
        xc = board[0] / 2
        g = translate(g, xc - (gb[0] + gb[2]) / 2, y_bottom - gb[1])
        offset = float(min(max(offset, -MAX_FEED_OFFSET), MAX_FEED_OFFSET))
        fx = xc + offset * (width / 2 - wf)
        ws = wf * max(stub_w, 1.0)
        feed = unary_union(
            [
                rect(fx - wf / 2, 0.0, fx + wf / 2, y_bottom + 0.02),
                rect(fx - ws / 2, y_bottom, fx + ws / 2, tip),
            ]
        )
        bottom = full_ground(board).difference(g)
        if not bottom.contains(Point(fx, tip - 1e-3)):
            raise invalid(
                "the feed stub does not end over ground beyond the slot",
                "STUB_NOT_OVER_GROUND",
            )
        params = {
            "scale": scale,
            "match": match,
            "simplify_factor": simplify_factor,
            "outline": outline_to_params(raw),
            "slot_extent_mm": max(width, height),
            "slot_extent_nominal_mm": ls0,
            "slot_aspect": round(aspect, 3),
            "slot_class": slot_class,
            "rotated": rotated,
            "feed_w_mm": wf,
            "feed_offset": offset,
            "stub_w_factor": max(stub_w, 1.0),
            "stub_beyond_mm": beyond,
            "ground_margin_mm": margin,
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
            feed_x=fx,
            feed_w=wf,
            params=params,
            notes=notes,
        )

    def param_bounds(self, design: Design) -> dict[str, tuple[float, float]]:
        return {
            "scale": (0.6, 1.6),
            "match": (0.5, 1.8),
            "offset": (-MAX_FEED_OFFSET, MAX_FEED_OFFSET),
            "stub_w": (1.0, 4.0),
        }

    def _extras(self, design: Design) -> dict[str, float]:
        return {
            "offset": float(design.params.get("feed_offset", 0.0)),
            "stub_w": float(design.params.get("stub_w_factor", 1.0)),
        }

    def rebuild(
        self, design: Design, *, scale: float | None = None, match: float | None = None
    ) -> Design:
        p = design.params
        return self.build(
            design.spec,
            design.substrate,
            outline=self._outline(design),
            scale=float(p.get("scale", 1.0)) if scale is None else scale,
            match=float(p.get("match", 1.0)) if match is None else match,
            simplify_factor=float(p.get("simplify_factor", 1.0)),
            **self._extras(design),
        )

    def rebuild_params(self, design: Design, params: dict[str, float]) -> Design:
        unknown = set(params) - set(self.param_bounds(design))
        if unknown:
            raise invalid(
                f"{self.id} does not tune {sorted(unknown)}; "
                f"tunable: {sorted(self.param_bounds(design))}",
                "PARAM_NOT_TUNABLE",
            )
        p = design.params
        extras: dict[str, float] = self._extras(design)
        extras.update({k: float(params[k]) for k in ("offset", "stub_w") if k in params})
        return self.build(
            design.spec,
            design.substrate,
            outline=self._outline(design),
            scale=params.get("scale", float(p.get("scale", 1.0))),
            match=params.get("match", float(p.get("match", 1.0))),
            simplify_factor=float(p.get("simplify_factor", 1.0)),
            **extras,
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
