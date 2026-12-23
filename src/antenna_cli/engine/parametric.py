"""HFSS variable names and per-solve equivalents for `antenna sweep`.

Names are unitless variables: `acli_scale` about the feed point, `acli_er`, `acli_tand`,
`acli_h`. Geometry expressions keep the nominal model identical at scale = 1.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..schemas import Design

SCALE = "acli_scale"
ER = "acli_er"
TAND = "acli_tand"
H = "acli_h"
VARIABLES = (SCALE, ER, TAND, H)


def scale_expr(value: float, origin: float, variable: str = SCALE, fmt: str = ".6f") -> str:
    """`value` scaled about `origin`: (value-origin)*variable+origin."""
    return f"({value - origin:{fmt}})*{variable}+{origin:{fmt}}"


def point_expr(x: float, y: float, cx: float, cy: float) -> tuple[str, str]:
    return scale_expr(x, cx), scale_expr(y, cy)


def variable_values(design: Design) -> dict[str, float]:
    return {
        SCALE: 1.0,
        ER: float(design.substrate.er),
        TAND: float(design.substrate.tand),
        H: float(design.substrate.h_mm),
    }


def apply_variables(design: Design, values: dict[str, float]) -> Design:
    """The per-solve equivalent of changing HFSS variables (used by the fallback backend)."""
    unknown = set(values) - set(VARIABLES)
    if unknown:
        raise ValueError(f"unknown HFSS variables {sorted(unknown)}; known {list(VARIABLES)}")
    params = dict(design.params)
    layers = design.layers
    if SCALE in values:
        factor = float(values[SCALE])
        params["scale"] = factor
        if abs(factor - 1.0) > 1e-9:
            from shapely.affinity import scale as shp_scale

            from ..geometry import from_models, rect, to_models

            w, h = design.board_mm
            board = rect(0.0, 0.0, w, h)
            origin = (float(design.port.x_mm), 0.0)
            scaled_layers: dict[str, list[Any]] = {}
            for name, polys in design.layers.items():
                if not polys:
                    scaled_layers[name] = []
                    continue
                geom = shp_scale(
                    from_models(polys), xfact=factor, yfact=factor, origin=origin
                ).intersection(board)
                scaled_layers[name] = to_models(geom)
            layers = scaled_layers
    sub = design.substrate.model_copy(
        update={
            k: float(values[name])
            for k, name in (("er", ER), ("tand", TAND), ("h_mm", H))
            if name in values
        }
    )
    return design.model_copy(update={"params": params, "substrate": sub, "layers": layers})


def parse_sweep(spec: str) -> tuple[str, list[float]]:
    """`acli_scale=0.95:1.05:5` -> (name, 5 values). `a,b,c` and `start:stop:step` too."""
    if "=" not in spec:
        raise ValueError(f"sweep {spec!r} must be NAME=values")
    name, raw = spec.split("=", 1)
    name = name.strip()
    if name not in VARIABLES:
        raise ValueError(f"unknown variable {name!r}; known {list(VARIABLES)}")
    parts = raw.split(":")
    if len(parts) == 1:
        values = [float(x) for x in raw.split(",") if x.strip()]
    elif len(parts) == 3:
        start, stop, step_or_count = (float(x) for x in parts)
        if step_or_count <= 0 or int(step_or_count) != step_or_count:
            raise ValueError("the third field must be a positive integer point count")
        n = int(step_or_count)
        if n < 1:
            raise ValueError("need at least one point")
        values = [start] if n == 1 else list(_linspace(start, stop, n))
    else:
        raise ValueError(f"cannot read sweep values {raw!r}")
    if not values:
        raise ValueError(f"no values in sweep {spec!r}")
    return name, [float(v) for v in values]


def _linspace(start: float, stop: float, n: int) -> Iterable[float]:
    step = (stop - start) / (n - 1)
    return [start + i * step for i in range(n)]


def combinations(*sweeps: tuple[str, list[float]]) -> list[dict[str, float]]:
    combos: list[dict[str, float]] = [{}]
    for name, values in sweeps:
        combos = [{**c, name: v} for c in combos for v in values]
    return combos


def as_record(values: dict[str, Any]) -> dict[str, float]:
    return {k: float(values[k]) for k in VARIABLES if k in values}
