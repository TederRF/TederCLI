"""Two-element MIMO patch family (C7). Real HFSS golden pending."""

from __future__ import annotations

from typing import ClassVar

from shapely.affinity import translate
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..geometry import from_models, to_models
from ..schemas import Design, Spec, Substrate
from ..synth import equations as eq
from .base import Family, board_or_error, full_ground
from .patch import RectPatch


class MimoPatch2(Family):
    """Two rectangular patches on one ground, edge-to-edge spacing `spacing` wavelengths."""

    id: ClassVar[str] = "mimo-patch-2"
    type_id: ClassVar[str] = "mimo-patch-2"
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
        first = RectPatch().build(
            spec.model_copy(update={"size_mm": None}), substrate, scale=scale, match=match
        )
        gap = 0.5 * eq.wavelength_mm(spec.freq_ghz)
        w, h = first.board_mm
        board = board_or_error(spec, 2 * w + gap, h, self.id)
        dx = w + gap
        first_top = from_models(first.layers["top"])
        top = unary_union([first_top, translate(first_top, xoff=dx)])
        bottom = full_ground(board)
        ports = [
            first.port.model_copy(update={"name": "P1"}),
            first.port.model_copy(update={"name": "P2", "x_mm": first.port.x_mm + dx}),
        ]
        params = {
            **{k: v for k, v in first.params.items() if k != "outline"},
            "element_spacing_mm": gap,
            "element_board_mm": [w, h],
        }
        return first.model_copy(
            update={
                "name": f"mimo_patch_2_{spec.freq_ghz:g}GHz",
                "family": self.id,
                "spec": spec,
                "board_mm": board,
                "layers": {"top": to_models(top), "bottom": to_models(bottom)},
                "port": ports[0],
                "ports": ports,
                "vias": [],
                "params": params,
                "notes": [
                    *first.notes,
                    f"two-element MIMO, edge spacing {gap:.2f} mm (0.5 lambda); "
                    "tune one element and mirror",
                ],
            }
        )

    def f0_model(self, design: Design) -> float:
        return RectPatch().f0_model(design)
