"""HFSS Student mesh budget estimator.

This is a heuristic. It models the tetrahedron count as the sum of an air term, a
substrate term and a copper-edge term. The constants are anchored on **one** finished
run in this project: a 40 x 40 mm FR-4 monopole at 2.45 GHz that converged at 22,502
tetrahedra. Treat estimates as a guard rail, not a prediction. The tool refuses to start
a solve only when the estimate exceeds the cap, and warns above `warn_fraction`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import AntennaError, ExitCode
from .families import get_family
from .geometry import from_models
from .profile import STUDENT, SolverProfile
from .schemas import Design
from .synth import equations as eq

# Empirical model constants; only the 2.45 GHz 40x40 mm anchor below is regression-checked.
AIR_TETS_PER_LAMBDA3 = 12_850.0
AIR_VOLUME_EXPONENT = 0.45
SUBSTRATE_TETS_PER_H3 = 6.5
EDGE_TETS_PER_H_OF_PERIMETER = 40.0
SURFACE_PER_VOLUME_POW = 5.0  # surface ~ 5 * N_vol^(2/3)
MIN_AIR_MARGIN_FRACTION = 1 / 8  # of lambda0; below this accuracy suffers
DEFAULT_AIR_MARGIN_FRACTION = 1 / 4
SIMPLIFY_STEPS = (2.0, 4.0, 8.0)

# The anchor run, used by tests to guard the calibration.
ANCHOR = {"board_mm": (40.0, 40.0), "freq_ghz": 2.45, "h_mm": 1.524, "tets": 22_502}


@dataclass
class MeshEstimate:
    volume_elements: int
    surface_elements: int
    max_volume: int
    max_surface: int
    air_margin_mm: float
    warnings: list[str] = field(default_factory=list)

    @property
    def within_budget(self) -> bool:
        return self.volume_elements <= self.max_volume and self.surface_elements <= self.max_surface

    def to_dict(self) -> dict[str, Any]:
        return {
            "volume_elements": self.volume_elements,
            "surface_elements": self.surface_elements,
            "max_volume": self.max_volume,
            "max_surface": self.max_surface,
            "within_budget": self.within_budget,
            "air_margin_mm": round(self.air_margin_mm, 2),
            "warnings": self.warnings,
            "heuristic": True,
        }


def _geometry_complexity(design: Design) -> tuple[int, int]:
    """Return `(total_vertices, total_holes)` across copper layers."""
    verts = 0
    holes = 0
    for layer in ("top", "bottom"):
        g = from_models(design.layers.get(layer, []))
        polys = list(getattr(g, "geoms", [g])) if not g.is_empty else []
        for p in polys:
            if hasattr(p, "exterior"):
                verts += len(p.exterior.coords)
                for r in p.interiors:
                    verts += len(r.coords)
                    holes += 1
    return verts, holes


def estimate_ram_gb(design: Design, est: MeshEstimate, *, tasks: int = 1) -> float:
    """Conservative peak host-RAM estimate (GB) accounting for mesh, vertices, and holes."""
    verts, holes = _geometry_complexity(design)
    # Anchored on measured runs: ~22.5k tets -> ~1.6 GB, ~172k tets / 374 holes -> ~15.1 GB sweep.
    base_gb = 0.8 + (est.volume_elements / 120_000.0) * 3.8
    hole_gb = holes * 0.008 + verts * 0.00012
    task_mult = 1.0 + 0.55 * max(0, int(tasks) - 1)
    return round((base_gb + hole_gb) * task_mult, 2)


def _perimeter(design: Design) -> float:
    total = 0.0
    for layer in ("top", "bottom"):
        g = from_models(design.layers.get(layer, []))
        total += float(g.length)
    return total


def estimate_mesh(
    design: Design,
    profile: SolverProfile = STUDENT,
    *,
    air_margin_fraction: float = DEFAULT_AIR_MARGIN_FRACTION,
) -> MeshEstimate:
    f = design.spec.freq_ghz
    lam = eq.wavelength_mm(f)
    margin = air_margin_fraction * lam  # air box sized at the lowest frequency of interest
    # Mesh density follows the highest frequency of interest (wideband designs solve up to it).
    lam_hi = eq.wavelength_mm(max(f, design.spec.band_ghz()[1]))
    w, hb = design.board_mm
    h = design.substrate.h_mm
    v_air = (w + 2 * margin) * (hb + 2 * margin) * (h + 2 * margin)
    v_sub = w * hb * h
    n_air = AIR_TETS_PER_LAMBDA3 * (v_air / lam_hi**3) ** AIR_VOLUME_EXPONENT
    n_sub = SUBSTRATE_TETS_PER_H3 * v_sub / h**3
    n_edge = EDGE_TETS_PER_H_OF_PERIMETER * _perimeter(design) / h
    n_vol = int(round(n_air + n_sub + n_edge))
    n_surf = int(round(SURFACE_PER_VOLUME_POW * n_vol ** (2 / 3)))
    est = MeshEstimate(
        volume_elements=n_vol,
        surface_elements=n_surf,
        max_volume=profile.max_volume_elements,
        max_surface=profile.max_surface_elements,
        air_margin_mm=margin,
    )
    verts, holes = _geometry_complexity(design)
    if holes >= 100 or verts >= 4000:
        est.warnings.append(
            f"complex copper geometry ({verts} vertices, {holes} holes); "
            f"estimated peak RAM ~{estimate_ram_gb(design, est, tasks=profile.tasks):.1f} GB"
        )
    if est.within_budget and (
        n_vol > profile.warn_fraction * profile.max_volume_elements
        or n_surf > profile.warn_fraction * profile.max_surface_elements
    ):
        est.warnings.append(
            f"estimate is above {int(profile.warn_fraction * 100)} % of the {profile.name} cap; "
            "the real mesh may exceed it"
        )
    return est


def fit_to_budget(
    design: Design, profile: SolverProfile = STUDENT
) -> tuple[Design, MeshEstimate, list[str]]:
    """Return a design that fits the mesh cap, the estimate, and the changes made.

    Order: (1) simplify image outlines, (2) shrink the air margin to the minimum safe value.
    Raises exit code 4 / `STUDENT_MESH_LIMIT` when nothing fits.
    """
    changes: list[str] = []
    current = design
    est = estimate_mesh(current, profile)
    if est.within_budget:
        return current, est, changes
    family = get_family(design.family)
    if family.needs_outline:
        for factor in SIMPLIFY_STEPS:
            try:
                extras: dict[str, Any] = {}
                get_extras = getattr(family, "_extras", None)
                if callable(get_extras):
                    extras = dict(get_extras(current))
                candidate = family.build(
                    current.spec,
                    current.substrate,
                    outline=_outline_of(current),
                    scale=float(current.params.get("scale", 1.0)),
                    match=float(current.params.get("match", 1.0)),
                    simplify_factor=factor,
                    **extras,
                )
            except AntennaError:
                break
            est = estimate_mesh(candidate, profile)
            changes.append(f"simplified outline with tolerance x{factor:g}")
            current = candidate
            if est.within_budget:
                return current, est, changes
    est = estimate_mesh(current, profile, air_margin_fraction=MIN_AIR_MARGIN_FRACTION)
    changes.append(f"reduced air margin to lambda/{int(1 / MIN_AIR_MARGIN_FRACTION)}")
    if est.within_budget:
        est.warnings.append("air margin reduced to the minimum safe value; accuracy may suffer")
        return current, est, changes
    raise AntennaError(
        f"estimated mesh {est.volume_elements} volume / {est.surface_elements} surface elements "
        f"exceeds the {profile.name} caps ({profile.max_volume_elements} / "
        f"{profile.max_surface_elements}) even after simplification",
        code=ExitCode.SOLVER_ERROR,
        subcode="STUDENT_MESH_LIMIT",
        details={**est.to_dict(), "changes_tried": changes},
    )


def _outline_of(design: Design) -> Any:
    from .geometry import from_models as _from
    from .schemas import PolygonModel

    return _from([PolygonModel(**p) for p in design.params["outline"]])
