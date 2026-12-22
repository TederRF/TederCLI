"""Finite planar arrays built from a solved element design (C6).

The array is real HFSS geometry: the element copper is copied on a regular grid, the
ground is one plane, and every element gets its own port. Beam steering is applied in
post-processing as complex far-field weights per port.
"""

from __future__ import annotations

import math
from typing import Any

from shapely.affinity import translate
from shapely.ops import unary_union

from .errors import invalid
from .geometry import from_models, to_models
from .schemas import Design, Port, Via


def parse_grid(text: str) -> tuple[int, int]:
    try:
        nx, ny = (int(x) for x in text.lower().split("x"))
    except ValueError:
        raise invalid(f"grid {text!r} must be NxM, for example 1x4", "BAD_GRID") from None
    if nx < 1 or ny < 1 or nx * ny > 64:
        raise invalid("grid must be 1..64 elements", "BAD_GRID")
    return nx, ny


def build_array(
    element: Design,
    *,
    nx: int = 1,
    ny: int = 1,
    spacing_mm: tuple[float, float] | None = None,
) -> Design:
    """Copy an element on an (nx, ny) grid with its own port on every element."""
    if nx < 1 or ny < 1:
        raise invalid("array dimensions must be positive", "BAD_GRID")
    w, h = element.board_mm
    dx, dy = spacing_mm or (
        0.5 * 300.0 / element.spec.freq_ghz,
        0.5 * 300.0 / element.spec.freq_ghz,
    )
    width = nx * w + (nx - 1) * dx
    height = ny * h + (ny - 1) * dy
    top0 = from_models(element.layers.get("top", []))
    bottom0 = from_models(element.layers.get("bottom", []))
    tops, bottoms = [], []
    ports: list[Port] = []
    vias: list[Via] = []
    for j in range(ny):
        for i in range(nx):
            x, y = i * (w + dx), j * (h + dy)
            tops.append(translate(top0, xoff=x, yoff=y))
            bottoms.append(translate(bottom0, xoff=x, yoff=y))
            ports.append(
                element.port.model_copy(
                    update={
                        "name": f"P{len(ports) + 1}",
                        "x_mm": element.port.x_mm + x,
                        "y_mm": element.port.y_mm + y,
                    }
                )
            )
            vias.extend(
                v.model_copy(update={"x_mm": v.x_mm + x, "y_mm": v.y_mm + y}) for v in element.vias
            )
    top = unary_union(tops)
    bottom = unary_union(bottoms)
    spec = element.spec
    if spec.size_mm and (width > spec.size_mm[0] + 1e-9 or height > spec.size_mm[1] + 1e-9):
        raise invalid(
            f"array {nx}x{ny} needs {width:.1f} x {height:.1f} mm but the limit is "
            f"{spec.size_mm[0]} x {spec.size_mm[1]} mm",
            "SIZE_TOO_SMALL",
        )
    return element.model_copy(
        update={
            "name": f"{element.name}_array{nx}x{ny}",
            "board_mm": (round(width, 3), round(height, 3)),
            "layers": {"top": to_models(top), "bottom": to_models(bottom)},
            "port": ports[0],
            "ports": ports,
            "vias": vias,
            "params": {
                **element.params,
                "array": {
                    "nx": nx,
                    "ny": ny,
                    "spacing_mm": [dx, dy],
                    "element_family": element.family,
                },
            },
            "notes": [
                *element.notes,
                f"{nx}x{ny} array, {dx:.2f} x {dy:.2f} mm pitch, {len(ports)} ports",
            ],
        }
    )


def scan_phases(spacing_mm: float, freq_ghz: float, theta_deg: float, n: int) -> list[float]:
    """Progressive phase (degrees) per element for a linear array steered to theta."""
    k0 = 2 * math.pi * freq_ghz / 300.0  # rad/mm
    step = -k0 * spacing_mm * math.sin(math.radians(theta_deg)) * 180.0 / math.pi
    return [i * step for i in range(n)]


def array_factor(
    weights: list[complex], positions_mm: list[float], theta_deg: float, freq_ghz: float
) -> complex:
    """Complex array factor for one direction (1-D positions)."""
    k0 = 2 * math.pi * freq_ghz / 300.0
    total = 0j
    for w, x in zip(weights, positions_mm, strict=True):
        total += w * complex(math.cos(k0 * x * math.sin(math.radians(theta_deg))), 0)
    return total


def metadata(design: Design) -> dict[str, Any]:
    return dict(design.params.get("array") or {})
