"""Trace a clean silhouette or logo (PNG, JPG, SVG) into a polygon."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from shapely.affinity import scale, translate
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from ..errors import AntennaError, invalid
from .svg import read_svg

MAX_FILE_BYTES = 20_000_000
MAX_PIXELS = 40_000_000
MAX_TRACE_SIDE = 512
RASTER_SUFFIXES = {".png", ".jpg", ".jpeg"}
MIN_COMPONENT_FRACTION = 0.002  # drop specks smaller than 0.2 % of the image area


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


def _load_mask(
    path: Path,
    *,
    invert: bool = False,
    threshold: int | None = None,
    bg: str = "auto",
    max_side: int = MAX_TRACE_SIDE,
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
            scale_f = max(64, max_side) / max(width, height)
            work: Image.Image = im
            if scale_f < 1:
                work = im.resize(
                    (max(1, round(width * scale_f)), max(1, round(height * scale_f))),
                    Image.Resampling.LANCZOS,
                )
            rgba = work.convert("RGBA")
    except AntennaError:
        raise
    except (OSError, Image.DecompressionBombError, ValueError) as exc:
        raise invalid(f"cannot read image: {exc}", "IMAGE_UNREADABLE") from exc

    arr = np.asarray(rgba)
    alpha = arr[..., 3]
    if threshold is None and bg == "auto" and alpha.min() < 250:
        mask = alpha > 127
        info["mask_source"] = "alpha"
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
        try:
            import vtracer  # noqa: F401
        except ImportError as exc:
            raise invalid(
                "optional package 'vtracer' is not installed; install with `pip install antenna-cli[image]`",
                "MISSING_DEPENDENCY",
            ) from exc
        return "vtracer"
    if backend == "onnx":
        try:
            import onnxruntime  # noqa: F401
        except ImportError as exc:
            raise invalid(
                "optional package 'onnxruntime' is not installed; install with `pip install antenna-cli[image-seg]`",
                "MISSING_DEPENDENCY",
            ) from exc
        return "onnx"
    raise invalid(
        f"unknown tracing backend {backend!r}; use auto, otsu, vtracer, or onnx",
        "UNKNOWN_BACKEND",
    )


def trace(
    path: Path,
    *,
    keep: str = "largest",
    invert: bool = False,
    threshold: int | None = None,
    bg: str = "auto",
    max_side: int = MAX_TRACE_SIDE,
    backend: str = "auto",
    model_name: str = "u2netp",
    model_path: Path | None = None,
    allow_download: bool = False,
    confirm_download: Callable[[str], bool] | None = None,
) -> TraceResult:
    """Trace `path` into a polygon. `keep` is 'largest' or 'all' connected components."""
    if not path.is_file():
        raise invalid(f"image not found: {path}", "IMAGE_NOT_FOUND")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise invalid(f"image larger than {MAX_FILE_BYTES} bytes", "IMAGE_TOO_LARGE")
    selected_backend = _check_backend(backend)
    suffix = path.suffix.lower()
    report: dict[str, Any] = {
        "source": path.name,
        "type": suffix.lstrip("."),
        "backend": selected_backend,
    }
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
        else:
            mask, info = _load_mask(
                path, invert=invert, threshold=threshold, bg=bg, max_side=max_side
            )
        report.update(info)
        if not mask.any():
            raise invalid(
                "no foreground shape found in image; try --invert, --bg dark/light, or --threshold",
                "NO_SHAPE",
            )
        polys = _contours_to_polygons(mask)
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
    polys.sort(key=lambda p: p.area, reverse=True)
    total_area = sum(p.area for p in polys)
    kept = (
        [polys[0]]
        if keep == "largest"
        else [p for p in polys if p.area >= MIN_COMPONENT_FRACTION * total_area]
    )
    report["components_found"] = len(polys)
    report["components_kept"] = len(kept)
    from shapely.ops import unary_union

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
