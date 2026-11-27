"""Minimal, safe SVG-to-polygon reader (no external entities, no scripts, no network).

Supports path, polygon, polyline, rect, circle and ellipse, with transforms. Curves are
flattened to line segments. Stroke-only shapes are ignored (they have no filled area).
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ..errors import invalid

Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_NUM = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
_CMD = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]")
MAX_SVG_BYTES = 5_000_000
CURVE_STEPS = 16


def _mul(a: Matrix, b: Matrix) -> Matrix:
    return (
        a[0] * b[0] + a[2] * b[1],
        a[1] * b[0] + a[3] * b[1],
        a[0] * b[2] + a[2] * b[3],
        a[1] * b[2] + a[3] * b[3],
        a[0] * b[4] + a[2] * b[5] + a[4],
        a[1] * b[4] + a[3] * b[5] + a[5],
    )


def _parse_transform(text: str | None) -> Matrix:
    m = IDENTITY
    if not text:
        return m
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text):
        v = [float(x) for x in _NUM.findall(args)]
        if name == "translate" and v:
            t: Matrix = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0.0)
        elif name == "scale" and v:
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate" and v:
            a = math.radians(v[0])
            ca, sa = math.cos(a), math.sin(a)
            t = (ca, sa, -sa, ca, 0, 0)
            if len(v) == 3:
                t = _mul(_mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == "matrix" and len(v) == 6:
            t = (v[0], v[1], v[2], v[3], v[4], v[5])
        else:
            raise invalid(f"unsupported SVG transform {name!r}", "SVG_UNSUPPORTED")
        m = _mul(m, t)
    return m


def _apply(m: Matrix, p: tuple[float, float]) -> tuple[float, float]:
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def _arc_points(
    p0: tuple[float, float],
    p1: tuple[float, float],
    rx: float,
    ry: float,
    phi_deg: float,
    large: bool,
    sweep: bool,
) -> list[tuple[float, float]]:
    """SVG elliptical arc to points (endpoint to centre parameterisation)."""
    if rx == 0 or ry == 0 or p0 == p1:
        return [p1]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(phi_deg)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = x1p**2 / rx**2 + y1p**2 / ry**2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx**2 * ry**2 - rx**2 * y1p**2 - ry**2 * x1p**2
    den = rx**2 * y1p**2 + ry**2 * x1p**2
    coef = math.sqrt(max(0.0, num / den)) * (-1 if large == sweep else 1)
    cxp, cyp = coef * rx * y1p / ry, -coef * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (p0[0] + p1[0]) / 2
    cy = sp * cxp + cp * cyp + (p0[1] + p1[1]) / 2

    def ang(ux: float, uy: float, vx: float, vy: float) -> float:
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    pts = []
    for i in range(1, CURVE_STEPS + 1):
        t = t1 + dt * i / CURVE_STEPS
        x = cp * rx * math.cos(t) - sp * ry * math.sin(t) + cx
        y = sp * rx * math.cos(t) + cp * ry * math.sin(t) + cy
        pts.append((x, y))
    return pts


def _bezier(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = []
    for i in range(1, CURVE_STEPS + 1):
        t = i / CURVE_STEPS
        cur = list(pts)
        while len(cur) > 1:
            cur = [
                ((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1])
                for a, b in zip(cur[:-1], cur[1:], strict=False)
            ]
        out.append(cur[0])
    return out


def path_to_subpaths(d: str) -> list[list[tuple[float, float]]]:
    """Flatten an SVG path `d` attribute into closed point lists."""
    tokens = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|" + _NUM.pattern, d)
    subs: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    pos = (0.0, 0.0)
    start = pos
    last_ctrl: tuple[float, float] | None = None
    last_cmd = ""
    i = 0
    cmd = ""

    def nums(n: int) -> list[float]:
        nonlocal i
        if i + n > len(tokens) or any(_CMD.fullmatch(t) for t in tokens[i : i + n]):
            raise invalid("malformed SVG path data", "SVG_MALFORMED")
        vals = [float(t) for t in tokens[i : i + n]]
        i += n
        return vals

    while i < len(tokens):
        if _CMD.fullmatch(tokens[i]):
            cmd = tokens[i]
            i += 1
            if cmd in "Zz":
                if cur:
                    subs.append(cur)
                cur, pos = [], start
                last_cmd = cmd
                continue
        elif not cmd:
            raise invalid("malformed SVG path data", "SVG_MALFORMED")
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = pos if rel else (0.0, 0.0)
        if c == "M":
            x, y = nums(2)
            if cur:
                subs.append(cur)
            pos = (x + ox, y + oy)
            start = pos
            cur = [pos]
            cmd = "l" if rel else "L"
        elif c == "L":
            x, y = nums(2)
            pos = (x + ox, y + oy)
            cur.append(pos)
        elif c == "H":
            (x,) = nums(1)
            pos = (x + ox, pos[1])
            cur.append(pos)
        elif c == "V":
            (y,) = nums(1)
            pos = (pos[0], y + oy)
            cur.append(pos)
        elif c == "C":
            x1, y1, x2, y2, x, y = nums(6)
            p1, p2, p3 = (x1 + ox, y1 + oy), (x2 + ox, y2 + oy), (x + ox, y + oy)
            cur.extend(_bezier([pos, p1, p2, p3]))
            last_ctrl, pos = p2, p3
        elif c == "S":
            x2, y2, x, y = nums(4)
            p1 = (
                (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1])
                if last_ctrl and last_cmd.upper() in "CS"
                else pos
            )
            p2, p3 = (x2 + ox, y2 + oy), (x + ox, y + oy)
            cur.extend(_bezier([pos, p1, p2, p3]))
            last_ctrl, pos = p2, p3
        elif c == "Q":
            x1, y1, x, y = nums(4)
            p1, p2 = (x1 + ox, y1 + oy), (x + ox, y + oy)
            cur.extend(_bezier([pos, p1, p2]))
            last_ctrl, pos = p1, p2
        elif c == "T":
            x, y = nums(2)
            p1 = (
                (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1])
                if last_ctrl and last_cmd.upper() in "QT"
                else pos
            )
            p2 = (x + ox, y + oy)
            cur.extend(_bezier([pos, p1, p2]))
            last_ctrl, pos = p1, p2
        elif c == "A":
            rx, ry, rot, large, sweep, x, y = nums(7)
            p = (x + ox, y + oy)
            cur.extend(_arc_points(pos, p, rx, ry, rot, bool(large), bool(sweep)))
            pos = p
        last_cmd = cmd
        if c not in "CSQT":
            last_ctrl = None
    if cur:
        subs.append(cur)
    return subs


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _shape_polys(el: ET.Element, m: Matrix) -> list[BaseGeometry]:
    name = _local(el.tag)
    fill = (el.get("fill") or "").strip().lower()
    style = el.get("style") or ""
    if fill == "none" or "fill:none" in style.replace(" ", ""):
        return []
    rings: list[list[tuple[float, float]]] = []
    if name == "path":
        rings = path_to_subpaths(el.get("d", ""))
    elif name in ("polygon", "polyline"):
        v = [float(x) for x in _NUM.findall(el.get("points", ""))]
        rings = [list(zip(v[0::2], v[1::2], strict=False))]
    elif name == "rect":
        x, y = float(el.get("x", 0)), float(el.get("y", 0))
        w, h = float(el.get("width", 0)), float(el.get("height", 0))
        rings = [[(x, y), (x + w, y), (x + w, y + h), (x, y + h)]]
    elif name in ("circle", "ellipse"):
        cx, cy = float(el.get("cx", 0)), float(el.get("cy", 0))
        rx = float(el.get("r", el.get("rx", 0)))
        ry = float(el.get("r", el.get("ry", 0)))
        rings = [
            [
                (cx + rx * math.cos(2 * math.pi * k / 64), cy + ry * math.sin(2 * math.pi * k / 64))
                for k in range(64)
            ]
        ]
    else:
        return []
    shape: BaseGeometry | None = None
    for ring in rings:
        pts = [_apply(m, p) for p in ring]
        if len(pts) < 3:
            continue
        poly = Polygon(pts).buffer(0)
        shape = poly if shape is None else shape.symmetric_difference(poly)  # even-odd
    return [shape] if shape is not None and not shape.is_empty else []


def _walk(el: ET.Element, m: Matrix, out: list[BaseGeometry]) -> None:
    m = _mul(m, _parse_transform(el.get("transform")))
    name = _local(el.tag)
    if name in ("defs", "clipPath", "mask", "symbol", "style", "script", "image", "use"):
        if name in ("use", "image"):
            raise invalid(f"SVG element <{name}> is not supported", "SVG_UNSUPPORTED")
        return
    out.extend(_shape_polys(el, m))
    for child in el:
        _walk(child, m, out)


def read_svg(path: Path) -> BaseGeometry:
    """Return the filled area of an SVG as a shapely geometry (y axis pointing up)."""
    size = path.stat().st_size
    if size > MAX_SVG_BYTES:
        raise invalid(f"SVG larger than {MAX_SVG_BYTES} bytes", "IMAGE_TOO_LARGE")
    raw = path.read_bytes()
    lowered = raw.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise invalid("SVG with DOCTYPE or ENTITY declarations is rejected", "SVG_UNSAFE")
    try:
        root = ET.fromstring(raw)  # noqa: S314 - DOCTYPE/ENTITY rejected above
    except ET.ParseError as exc:
        raise invalid(f"SVG is not valid XML: {exc}", "SVG_MALFORMED") from exc
    shapes: list[BaseGeometry] = []
    _walk(root, IDENTITY, shapes)
    if not shapes:
        raise invalid("SVG contains no filled shapes", "NO_SHAPE")
    merged = unary_union(shapes)
    # SVG y points down; flip so the outline is upright.
    from shapely.affinity import scale

    return scale(merged, xfact=1.0, yfact=-1.0, origin=(0, 0))
