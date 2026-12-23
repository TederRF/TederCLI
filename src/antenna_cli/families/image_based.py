"""Families that use a traced image outline as radiator, ground slot or ground cut."""

from __future__ import annotations

from typing import ClassVar

from shapely.affinity import rotate, translate
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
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


def _feed_anchor_x(g: BaseGeometry, feed_w: float, offset: float = 0.0) -> tuple[float, float]:
    """Return `(fx, attach_y)` anchored onto a solid horizontal span near the bottom edge.

    Avoids the multi-lobe mean-x trap where averaging two feet lands in empty air.
    """
    poly = _single_polygon(g)
    minx, miny, maxx, maxy = poly.bounds
    width = maxx - minx
    height = maxy - miny
    desired_x = minx + width * (0.5 + 0.35 * max(-1.0, min(1.0, offset)))
    # Probe horizontal slices from bottom up until we intersect solid copper.
    for frac in (0.01, 0.03, 0.06, 0.1, 0.15, 0.25, 0.4):
        y = miny + frac * max(height, 1e-3)
        line = LineString([(minx - 1.0, y), (maxx + 1.0, y)])
        hit = poly.intersection(line)
        if hit.is_empty:
            continue
        segs = list(hit.geoms) if hasattr(hit, "geoms") else [hit]
        valid_segs = [s for s in segs if hasattr(s, "length") and float(s.length) >= 0.5 * feed_w]
        if not valid_segs:
            valid_segs = [s for s in segs if hasattr(s, "length") and float(s.length) > 0]
        if not valid_segs:
            continue
        # Pick the segment closest to desired_x (ties broken by widest span).
        best = min(
            valid_segs,
            key=lambda s: (
                abs((s.bounds[0] + s.bounds[2]) / 2.0 - desired_x),
                -float(s.length),
            ),
        )
        sx0, _, sx1, _ = best.bounds
        half = min(feed_w / 2.0, max(0.0, (sx1 - sx0) / 2.0))
        cx = min(max(desired_x, sx0 + half), sx1 - half)
        return float(cx), float(y)
    return float(poly.centroid.x), float(poly.centroid.y)


class ImageRadiator(Family):
    """Arbitrary top-layer copper radiator preserving the traced image silhouette.

    The silhouette stays upright (no silent 90-degree rotation) and connects to a 50-ohm
    microstrip feed anchored onto a solid bottom span. Defaults to a partial ground plane
    (printed monopole behavior) for wider bandwidth and easier matching of arbitrary shapes.
    """

    id: ClassVar[str] = "image-radiator"
    type_id: ClassVar[str] = "image-radiator"
    feed_id: ClassVar[str] = "microstrip-line"
    needs_outline: ClassVar[bool] = True
    supported: ClassVar[bool] = True
    experimental: ClassVar[bool] = True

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
        ground_mode: str = "partial",
        keep_islands: bool = False,
        fab_margin_mm: float = 0.0,
        min_iou: float | None = None,
    ) -> Design:
        raw = _require_outline(outline, self.id)
        er, h, f = substrate.er, substrate.h_mm, spec.freq_ghz
        notes = eq.check_substrate_thickness(h, f, er)
        notes.append(
            "image-radiator resonance depends on silhouette current path; verify and tune in HFSS"
        )
        # Printed monopole nominal length ~ lambda_g / 4 (scaled by user/optimizer `scale`).
        l0 = max(12.0, eq.slot_length_mm(f, er) * 0.55)
        wf = feed_width_mm(substrate)
        lf = max(FEED_MIN_LENGTH_MM, 2.5 * wf) * max(0.5, min(2.0, match))
        g = fit_to_extent(raw, l0 * scale)
        g, clean_report = clean_polygon(
            g,
            spec.fab_class,
            simplify_factor=simplify_factor,
            fab_margin_mm=fab_margin_mm,
            keep_islands=keep_islands,
            min_iou=min_iou,
        )
        gb = g.bounds
        width, height = gb[2] - gb[0], gb[3] - gb[1]
        margin = inset_margin_mm(substrate, f)
        need_w = width + 2 * margin
        need_h = lf + height + margin
        board_or_error(spec, need_w, need_h, self.id)
        board = (round(need_w, 3), round(need_h, 3))
        xc = board[0] / 2.0
        g = translate(g, xc - (gb[0] + gb[2]) / 2.0, lf - gb[1])
        fx, attach_y = _feed_anchor_x(g, wf, offset=offset)
        # Clamp feed inside board width with half-width clearance.
        fx = min(max(fx, wf / 2.0 + 0.1), board[0] - wf / 2.0 - 0.1)
        feed_top = min(board[1] - margin / 2.0, max(lf + 0.5, attach_y + 0.5))
        feed = rect(fx - wf / 2.0, 0.0, fx + wf / 2.0, feed_top)
        top = unary_union([g, feed]).buffer(0)
        if ground_mode == "full":
            bottom = full_ground(board)
        else:
            ground_l = max(1.0, lf - max(0.8, 0.5 * h))
            bottom = rect(0.0, 0.0, board[0], ground_l)
            notes.append(f"partial ground plane ({ground_l:.2f} mm) for printed-monopole bandwidth")
        params = {
            "scale": scale,
            "match": match,
            "simplify_factor": simplify_factor,
            "outline": outline_to_params(raw),
            "radiator_extent_mm": max(width, height),
            "radiator_extent_nominal_mm": l0,
            "feed_w_mm": wf,
            "feed_l_mm": round(lf, 4),
            "feed_offset": float(offset),
            "feed_attach_mm": [round(fx, 4), round(attach_y, 4)],
            "ground_mode": ground_mode,
            "keep_islands": keep_islands,
            "fab_margin_mm": fab_margin_mm,
            "min_iou": min_iou,
            "rotated": False,
            "clean": clean_report,
            "fidelity": clean_report.get("fidelity", {}),
        }
        return make_design(
            name=f"image_radiator_{f:g}GHz",
            family=self.id,
            spec=spec,
            substrate=substrate,
            board=board,
            top=top,
            bottom=bottom,
            feed_x=fx,
            feed_w=wf,
            params=params,
            notes=notes,
        )

    def param_bounds(self, design: Design) -> dict[str, tuple[float, float]]:
        return {
            "scale": (0.7, 1.5),
            "match": (0.6, 1.8),
            "offset": (-0.6, 0.6),
        }

    def _extras(self, design: Design) -> dict[str, object]:
        p = design.params
        return {
            "offset": float(p.get("feed_offset", 0.0)),
            "ground_mode": str(p.get("ground_mode", "partial")),
            "keep_islands": bool(p.get("keep_islands", False)),
            "fab_margin_mm": float(p.get("fab_margin_mm", 0.0)),
            "min_iou": p.get("min_iou"),
        }

    def rebuild(
        self, design: Design, *, scale: float | None = None, match: float | None = None
    ) -> Design:
        p = design.params
        extras = self._extras(design)
        return self.build(
            design.spec,
            design.substrate,
            outline=self._outline(design),
            scale=float(p.get("scale", 1.0)) if scale is None else scale,
            match=float(p.get("match", 1.0)) if match is None else match,
            simplify_factor=float(p.get("simplify_factor", 1.0)),
            offset=float(extras["offset"]),  # type: ignore[arg-type]
            ground_mode=str(extras["ground_mode"]),
            keep_islands=bool(extras["keep_islands"]),
            fab_margin_mm=float(extras["fab_margin_mm"]),  # type: ignore[arg-type]
            min_iou=extras["min_iou"] if isinstance(extras["min_iou"], float) else None,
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
        extras = self._extras(design)
        offset = float(params["offset"]) if "offset" in params else float(extras["offset"])  # type: ignore[arg-type]
        return self.build(
            design.spec,
            design.substrate,
            outline=self._outline(design),
            scale=params.get("scale", float(p.get("scale", 1.0))),
            match=params.get("match", float(p.get("match", 1.0))),
            simplify_factor=float(p.get("simplify_factor", 1.0)),
            offset=offset,
            ground_mode=str(extras["ground_mode"]),
            keep_islands=bool(extras["keep_islands"]),
            fab_margin_mm=float(extras["fab_margin_mm"]),  # type: ignore[arg-type]
            min_iou=extras["min_iou"] if isinstance(extras["min_iou"], float) else None,
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(
            design.spec.freq_ghz * p["radiator_extent_nominal_mm"] / p["radiator_extent_mm"]
        )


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
