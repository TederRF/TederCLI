"""Reconfigurable planar families: a slot with a switchable feed (C5).

`slot-switched` is the regular microstrip slot with a narrow gap in the feed line
covered by a series lumped RLC sheet. State `on` is a 1 ohm resistor, state `off` is a
0.1 pF capacitor. The states are solved one at a time.
"""

from __future__ import annotations

from typing import ClassVar

from shapely.geometry.base import BaseGeometry

from ..geometry import rect, to_models
from ..schemas import Design, LumpedElement, PolygonModel, Spec, Substrate
from .slot import MicrostripSlot

SWITCH_GAP_MM = 0.3
SWITCH_OVERLAP_MM = 0.2


class SwitchedSlot(MicrostripSlot):
    id: ClassVar[str] = "slot-switched"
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
        state: str = "on",
    ) -> Design:
        base = super().build(
            spec, substrate, scale=scale, match=match, simplify_factor=simplify_factor
        )
        p = base.params
        wf = float(p["feed_w_mm"])
        if state not in {"on", "off"}:
            from ..errors import invalid

            raise invalid(f"unknown switch state {state!r}; use on or off", "UNKNOWN_STATE")
        from .base import FEED_MIN_LENGTH_MM

        lf = max(FEED_MIN_LENGTH_MM, 3.0 * wf)
        gap_y = lf * 0.5
        gap = rect(
            base.port.x_mm - wf / 2 - SWITCH_OVERLAP_MM,
            gap_y - SWITCH_GAP_MM / 2,
            base.port.x_mm + wf / 2 + SWITCH_OVERLAP_MM,
            gap_y + SWITCH_GAP_MM / 2,
        )
        from ..geometry import from_models

        top_geom = from_models(base.layers["top"]).difference(
            rect(
                base.port.x_mm - wf / 2,
                gap_y - SWITCH_GAP_MM / 2,
                base.port.x_mm + wf / 2,
                gap_y + SWITCH_GAP_MM / 2,
            )
        )
        states = {"on": {"r_ohm": 1.0, "c_pf": 0.0}, "off": {"r_ohm": 0.0, "c_pf": 0.1}}
        lumped = LumpedElement(
            name="switch",
            polygon=PolygonModel(exterior=[list(pt) for pt in gap.exterior.coords[:-1]]),
            kind="rlc",
            connection="series",
            r_ohm=states[state]["r_ohm"],
            c_pf=states[state]["c_pf"],
            states=states,
        )
        return base.model_copy(
            update={
                "family": self.id,
                "layers": {"top": to_models(top_geom), "bottom": base.layers["bottom"]},
                "lumped": [lumped],
                "params": {**p, "state": state, "switch_gap_mm": SWITCH_GAP_MM},
                "notes": [
                    *base.notes,
                    "feed switch: state on = 1 ohm, off = 0.1 pF (series lumped element)",
                ],
            }
        )

    def f0_model(self, design: Design) -> float:
        p = design.params
        return float(design.spec.freq_ghz * p["slot_l_nominal_mm"] / p["slot_l_mm"])
