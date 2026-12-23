"""Deterministic pre-trace recipe shared between interactive GUI, CLI, and MCP."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass


@dataclass
class EditRecipe:
    """Deterministic pre-trace recipe shared between interactive GUI, CLI, and MCP."""

    recipe_version: int = 1
    route: str = "auto"  # "auto" | "grid" | "vector" | "photo"
    crop_xyxy_px: tuple[int, int, int, int] | None = None
    threshold_mode: str = "otsu"  # "otsu" | "manual" | "adaptive"
    threshold: int | None = None
    adaptive_block_px: int = 31
    adaptive_offset: float = 8.0
    bg: str = "auto"
    invert: bool = False
    keep: str = "largest"
    drop_components: tuple[int, ...] = ()
    grid_rows: int | None = None
    grid_cols: int | None = None
    preserve_corners: bool = False
    bridge: bool = False
    ram_limit_gb: float = 12.0

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, raw: str) -> EditRecipe:
        data = json.loads(raw)
        if data.get("crop_xyxy_px") is not None:
            data["crop_xyxy_px"] = tuple(int(v) for v in data["crop_xyxy_px"])
        if data.get("drop_components") is not None:
            data["drop_components"] = tuple(int(v) for v in data["drop_components"])
        return cls(**data)
