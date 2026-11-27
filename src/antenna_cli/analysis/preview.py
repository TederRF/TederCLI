"""Dependency-light PNG previews (Pillow only)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from ..geometry import from_models
from ..schemas import Design

PX_PER_MM = 12
MARGIN_PX = 20
BOARD = (30, 90, 50)
TOP = (212, 175, 55)
GROUND = (70, 110, 190)
PORT = (220, 40, 40)


def _polys(g: BaseGeometry) -> list[Polygon]:
    if g.is_empty:
        return []
    return list(g.geoms) if isinstance(g, MultiPolygon) else [g]


def _draw(
    draw: ImageDraw.ImageDraw,
    g: BaseGeometry,
    height_px: int,
    fill: tuple[int, int, int] | None,
    outline: tuple[int, int, int] | None,
    bg: tuple[int, int, int],
) -> None:
    def xy(pts: object) -> list[tuple[float, float]]:
        return [(MARGIN_PX + x * PX_PER_MM, height_px - MARGIN_PX - y * PX_PER_MM) for x, y in pts]  # type: ignore[attr-defined]

    for p in _polys(g):
        draw.polygon(xy(p.exterior.coords), fill=fill, outline=outline)
        for hole in p.interiors:
            draw.polygon(xy(hole.coords), fill=bg, outline=outline)


def render_design(design: Design, path: Path) -> Path:
    """Side-by-side top and bottom copper view."""
    w, h = design.board_mm
    pw, ph = int(w * PX_PER_MM) + 2 * MARGIN_PX, int(h * PX_PER_MM) + 2 * MARGIN_PX
    img = Image.new("RGB", (2 * pw, ph), (245, 245, 245))
    for k, (layer, color) in enumerate((("top", TOP), ("bottom", GROUND))):
        tile = Image.new("RGB", (pw, ph), (245, 245, 245))
        d = ImageDraw.Draw(tile)
        d.rectangle((MARGIN_PX, MARGIN_PX, MARGIN_PX + w * PX_PER_MM, ph - MARGIN_PX), fill=BOARD)
        _draw(d, from_models(design.layers.get(layer, [])), ph, color, None, BOARD)
        if layer == "top":
            px = MARGIN_PX + design.port.x_mm * PX_PER_MM
            py = ph - MARGIN_PX
            half = design.port.width_mm / 2 * PX_PER_MM
            d.line((px - half, py, px + half, py), fill=PORT, width=3)
        d.text((MARGIN_PX, 4), f"{layer} copper  {w:.1f} x {h:.1f} mm", fill=(0, 0, 0))
        img.paste(tile, (k * pw, 0))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def render_outline(geom: BaseGeometry, path: Path, max_px: int = 480) -> Path:
    minx, miny, maxx, maxy = geom.bounds
    w, h = maxx - minx, maxy - miny
    k = max_px / max(w, h)
    img = Image.new(
        "RGB", (int(w * k) + 2 * MARGIN_PX, int(h * k) + 2 * MARGIN_PX), (255, 255, 255)
    )
    d = ImageDraw.Draw(img)
    hpx = img.size[1]
    for p in _polys(geom):
        d.polygon(
            [
                (MARGIN_PX + (x - minx) * k, hpx - MARGIN_PX - (y - miny) * k)
                for x, y in p.exterior.coords
            ],
            fill=(30, 30, 30),
        )
        for hole in p.interiors:
            d.polygon(
                [
                    (MARGIN_PX + (x - minx) * k, hpx - MARGIN_PX - (y - miny) * k)
                    for x, y in hole.coords
                ],
                fill=(255, 255, 255),
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path
