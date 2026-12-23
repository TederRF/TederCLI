"""Trace a clean silhouette, logo, pixel grid, or photo (PNG, JPG, SVG) into a polygon."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter
from shapely.affinity import scale, translate
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..errors import AntennaError, invalid
from .svg import read_svg

MAX_FILE_BYTES = 20_000_000
MAX_PIXELS = 40_000_000
MAX_TRACE_SIDE = 512
RASTER_SUFFIXES = {".png", ".jpg", ".jpeg"}
MIN_COMPONENT_FRACTION = 0.002  # drop specks smaller than 0.2 % of the image area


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


@dataclass
class TraceResult:
    """Outline in unit-less coordinates, origin at its lower-left, y up."""

    geometry: BaseGeometry
    width: float
    height: float
    report: dict[str, Any] = field(default_factory=dict)


def _otsu(gray: np.ndarray) -> int:
    hist = np.bincount(gray.ravel(), minlength=256).astype(float)
    total = hist.sum()
    sum_all = float(np.dot(np.arange(256), hist))
    best, thresh = -1.0, 127
    w0 = 0.0
    sum0 = 0.0
    for t in range(256):
        w0 += hist[t]
        if w0 == 0:
            continue
        w1 = total - w0
        if w1 == 0:
            break
        sum0 += t * hist[t]
        m0, m1 = sum0 / w0, (sum_all - sum0) / w1
        var = w0 * w1 * (m0 - m1) ** 2
        if var > best:
            best, thresh = var, t
    return thresh


def _adaptive_mask(
    gray_im: Image.Image, *, block_px: int = 31, offset: float = 8.0, bg: str = "auto"
) -> tuple[np.ndarray, dict[str, Any]]:
    """Local box-mean adaptive threshold (handles uneven paper/shadow lighting, zero OpenCV)."""
    radius = max(3, int(block_px) // 2)
    blurred = np.asarray(gray_im.filter(ImageFilter.BoxBlur(radius)), dtype=np.float32)
    gray = np.asarray(gray_im, dtype=np.float32)
    if bg == "dark":
        mask = gray > (blurred + float(offset))
        background_is_light = False
    else:
        mask = gray < (blurred - float(offset))
        background_is_light = True
    return mask, {
        "mask_source": "adaptive",
        "adaptive_block_px": radius * 2 + 1,
        "adaptive_offset": float(offset),
        "background": "light" if background_is_light else "dark",
    }


def _load_mask(
    path: Path,
    *,
    invert: bool = False,
    threshold: int | None = None,
    threshold_mode: str = "otsu",
    adaptive_block_px: int = 31,
    adaptive_offset: float = 8.0,
    bg: str = "auto",
    max_side: int = MAX_TRACE_SIDE,
    crop_xyxy_px: tuple[int, int, int, int] | None = None,
    nearest_resample: bool = False,
) -> tuple[np.ndarray, dict[str, Any]]:
    try:
        with Image.open(path) as im:
            im.load()
            width, height = im.size
            if width * height > MAX_PIXELS:
                raise invalid(
                    f"image has {width * height} pixels; limit is {MAX_PIXELS}", "IMAGE_TOO_LARGE"
                )
            info: dict[str, Any] = {"source_size_px": [width, height], "mode": im.mode}
            work: Image.Image = im
            if crop_xyxy_px is not None:
                x0, y0, x1, y1 = crop_xyxy_px
                x0 = max(0, min(width - 1, int(x0)))
                y0 = max(0, min(height - 1, int(y0)))
                x1 = max(x0 + 1, min(width, int(x1)))
                y1 = max(y0 + 1, min(height, int(y1)))
                work = work.crop((x0, y0, x1, y1))
                width, height = work.size
                info["crop_xyxy_px"] = [x0, y0, x1, y1]
            scale_f = max(64, max_side) / max(width, height)
            if scale_f < 1:
                resample = (
                    Image.Resampling.NEAREST if nearest_resample else Image.Resampling.LANCZOS
                )
                work = work.resize(
                    (max(1, round(width * scale_f)), max(1, round(height * scale_f))),
                    resample,
                )
            rgba = work.convert("RGBA")
    except AntennaError:
        raise
    except (OSError, Image.DecompressionBombError, ValueError) as exc:
        raise invalid(f"cannot read image: {exc}", "IMAGE_UNREADABLE") from exc

    arr = np.asarray(rgba)
    alpha = arr[..., 3]
    mode = "manual" if threshold is not None else threshold_mode
    if mode == "otsu" and bg == "auto" and alpha.min() < 250:
        mask = alpha > 127
        info["mask_source"] = "alpha"
    elif mode == "adaptive":
        mask, ainfo = _adaptive_mask(
            rgba.convert("L"),
            block_px=adaptive_block_px,
            offset=adaptive_offset,
            bg=bg,
        )
        info.update(ainfo)
    else:
        gray = np.asarray(rgba.convert("L"))
        t = int(threshold) if threshold is not None else _otsu(gray)
        t = max(0, min(255, t))
        if bg == "light":
            background_is_light = True
        elif bg == "dark":
            background_is_light = False
        else:
            border = np.concatenate([gray[0], gray[-1], gray[:, 0], gray[:, -1]])
            background_is_light = float(border.mean()) > t
        mask = gray <= t if background_is_light else gray > t
        info["mask_source"] = "manual" if threshold is not None else "otsu"
        info["otsu_threshold"] = int(t)
        info["background"] = "light" if background_is_light else "dark"
    if invert:
        mask = ~mask
        info["inverted"] = True
    return mask, info


def _mask_to_grid_rects(
    mask: np.ndarray, *, grid_size: tuple[int, int] | None = None
) -> list[Polygon]:
    """Convert a binary mask into exact Manhattan axis-aligned rectangles (zero bevels)."""
    h, w = mask.shape
    if grid_size is not None:
        rows, cols = max(1, int(grid_size[0])), max(1, int(grid_size[1]))
        grid = np.zeros((rows, cols), dtype=bool)
        for r in range(rows):
            y0, y1 = int(r * h / rows), max(int(r * h / rows) + 1, int((r + 1) * h / rows))
            for c in range(cols):
                x0, x1 = int(c * w / cols), max(int(c * w / cols) + 1, int((c + 1) * w / cols))
                grid[r, c] = bool(mask[y0:y1, x0:x1].mean() >= 0.5)
        work = grid
    else:
        work = mask
    gh, gw = work.shape
    rects: list[Polygon] = []
    for r in range(gh):
        row = work[r]
        ry0 = float(gh - 1 - r)
        ry1 = float(gh - r)
        c = 0
        while c < gw:
            if not row[c]:
                c += 1
                continue
            start = c
            while c < gw and row[c]:
                c += 1
            rects.append(box(float(start), ry0, float(c), ry1))
    if not rects:
        return []
    merged = unary_union(rects).buffer(0)
    if isinstance(merged, Polygon):
        return [merged]
    if isinstance(merged, MultiPolygon):
        return [p for p in merged.geoms if isinstance(p, Polygon) and p.area > 0]
    return []


def _contours_to_polygons(mask: np.ndarray) -> list[Polygon]:
    import contourpy

    padded = np.pad(mask.astype(float), 1)
    gen = contourpy.contour_generator(z=padded, fill_type=contourpy.FillType.OuterOffset)
    filled: Any = gen.filled(0.5, 1.5)  # FillType.OuterOffset -> (points list, offsets list)
    points_list, offsets_list = filled[0], filled[1]
    height = padded.shape[0]
    polys: list[Polygon] = []
    for pts, offs in zip(points_list, offsets_list, strict=True):
        rings = []
        for a, b in zip(offs[:-1], offs[1:], strict=True):
            ring = pts[a:b]
            rings.append([(float(x), float(height - 1 - y)) for x, y in ring])
        if len(rings[0]) < 4:
            continue
        poly = Polygon(rings[0], [r for r in rings[1:] if len(r) >= 4]).buffer(0)
        if isinstance(poly, Polygon) and not poly.is_empty:
            polys.append(poly)
        elif isinstance(poly, MultiPolygon):
            polys.extend(p for p in poly.geoms if not p.is_empty)
    return polys


def _check_backend(backend: str) -> str:
    if backend in ("auto", "otsu"):
        return "otsu"
    if backend == "vtracer":
        raise invalid(
            "backend 'vtracer' is not wired yet; use 'otsu' (with --threshold-mode adaptive for uneven lighting) or 'onnx'",
            "BACKEND_NOT_IMPLEMENTED",
        )
    if backend == "onnx":
        try:
            import onnxruntime  # noqa: F401
        except ImportError as exc:
            raise invalid(
                "optional package 'onnxruntime' is not installed; install with `pip install tedercli[image-seg]`",
                "MISSING_DEPENDENCY",
            ) from exc
        return "onnx"
    raise invalid(
        f"unknown tracing backend {backend!r}; use auto, otsu, or onnx",
        "UNKNOWN_BACKEND",
    )


def trace(
    path: Path,
    *,
    keep: str = "largest",
    invert: bool = False,
    threshold: int | None = None,
    threshold_mode: str = "otsu",
    adaptive_block_px: int = 31,
    adaptive_offset: float = 8.0,
    bg: str = "auto",
    max_side: int = MAX_TRACE_SIDE,
    backend: str = "auto",
    model_name: str = "u2netp",
    model_path: Path | None = None,
    allow_download: bool = False,
    confirm_download: Callable[[str], bool] | None = None,
    crop_xyxy_px: tuple[int, int, int, int] | None = None,
    drop_components: tuple[int, ...] = (),
    grid_size: tuple[int, int] | None = None,
    manhattan: bool = False,
) -> TraceResult:
    """Trace `path` into a polygon. `keep` is 'largest' or 'all' connected components."""
    if not path.is_file():
        raise invalid(f"image not found: {path}", "IMAGE_NOT_FOUND")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise invalid(f"image larger than {MAX_FILE_BYTES} bytes", "IMAGE_TOO_LARGE")
    selected_backend = _check_backend(backend)
    suffix = path.suffix.lower()
    use_manhattan = manhattan or (grid_size is not None)
    report: dict[str, Any] = {
        "source": path.name,
        "type": suffix.lstrip("."),
        "backend": selected_backend,
        "manhattan": use_manhattan,
    }
    if grid_size is not None:
        report["grid_size"] = [int(grid_size[0]), int(grid_size[1])]
    if suffix == ".svg":
        geom = read_svg(path)
        polys = [
            p
            for p in (geom.geoms if isinstance(geom, MultiPolygon) else [geom])
            if isinstance(p, Polygon)
        ]
        report["mask_source"] = "svg"
    elif suffix in RASTER_SUFFIXES:
        if selected_backend == "onnx":
            from .segment import segment_mask

            seg_thresh = float(threshold) / 255.0 if threshold is not None else 0.5
            mask, info = segment_mask(
                path,
                model_name=model_name,
                model_path=model_path,
                max_side=max_side,
                threshold=seg_thresh,
                invert=invert,
                allow_download=allow_download,
                confirm_download=confirm_download,
            )
            if crop_xyxy_px is not None:
                mh, mw = mask.shape
                x0, y0, x1, y1 = crop_xyxy_px
                sx = mw / max(1, int(info["source_size_px"][0]))
                sy = mh / max(1, int(info["source_size_px"][1]))
                cx0, cy0 = max(0, int(x0 * sx)), max(0, int(y0 * sy))
                cx1, cy1 = min(mw, max(cx0 + 1, int(x1 * sx))), min(mh, max(cy0 + 1, int(y1 * sy)))
                mask = mask[cy0:cy1, cx0:cx1]
                info["crop_xyxy_px"] = [x0, y0, x1, y1]
        else:
            mask, info = _load_mask(
                path,
                invert=invert,
                threshold=threshold,
                threshold_mode=threshold_mode,
                adaptive_block_px=adaptive_block_px,
                adaptive_offset=adaptive_offset,
                bg=bg,
                max_side=max_side,
                crop_xyxy_px=crop_xyxy_px,
                nearest_resample=use_manhattan,
            )
        report.update(info)
        if not mask.any():
            raise invalid(
                "no foreground shape found in image; try --invert, --bg dark/light, or --threshold",
                "NO_SHAPE",
            )
        polys = (
            _mask_to_grid_rects(mask, grid_size=grid_size)
            if use_manhattan
            else _contours_to_polygons(mask)
        )
    else:
        raise invalid(
            f"unsupported image type {suffix!r}; use PNG, JPG or SVG", "IMAGE_UNSUPPORTED"
        )

    polys = [p for p in polys if p.area > 0]
    if not polys:
        raise invalid(
            "no usable outline found in image; for SVGs convert stroke-only paths to filled shapes",
            "NO_SHAPE",
        )
    # Deterministic sort: largest area first, then lower-left bbox for stable component IDs.
    polys.sort(key=lambda p: (-p.area, p.bounds[1], p.bounds[0]))
    drop_set = set(drop_components)
    components_meta = [
        {
            "id": idx,
            "area_px2": round(float(p.area), 2),
            "bbox": [round(float(v), 2) for v in p.bounds],
            "dropped": idx in drop_set,
        }
        for idx, p in enumerate(polys)
    ]
    report["components_meta"] = components_meta[:64]
    eligible = [p for idx, p in enumerate(polys) if idx not in drop_set]
    if not eligible:
        raise invalid("all traced components were dropped", "NO_SHAPE")
    total_area = sum(p.area for p in eligible)
    kept = (
        [eligible[0]]
        if keep == "largest"
        else [p for p in eligible if p.area >= MIN_COMPONENT_FRACTION * total_area]
    )
    report["components_found"] = len(polys)
    report["components_dropped_by_user"] = len(polys) - len(eligible)
    report["components_kept"] = len(kept)

    geom = unary_union(kept)
    minx, miny, maxx, maxy = geom.bounds
    geom = translate(geom, -minx, -miny)
    w, h = maxx - minx, maxy - miny
    if min(w, h) <= 0:
        raise invalid("traced outline is degenerate", "NO_SHAPE")
    report["holes"] = sum(
        len(p.interiors) for p in (geom.geoms if isinstance(geom, MultiPolygon) else [geom])
    )
    return TraceResult(geometry=geom, width=w, height=h, report=report)


def fit_to_extent(geom: BaseGeometry, extent_mm: float) -> BaseGeometry:
    """Scale uniformly so the longer side equals `extent_mm`; keep lower-left at the origin."""
    minx, miny, maxx, maxy = geom.bounds
    longest = max(maxx - minx, maxy - miny)
    if longest <= 0:
        raise invalid("cannot scale a degenerate outline", "NO_SHAPE")
    out = scale(geom, xfact=extent_mm / longest, yfact=extent_mm / longest, origin=(minx, miny))
    ox, oy = out.bounds[0], out.bounds[1]
    return translate(out, -ox, -oy)
