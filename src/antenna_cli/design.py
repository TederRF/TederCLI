"""Design pipeline: spec (+ outline) -> recommended family and substrate -> checked design."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shapely.geometry.base import BaseGeometry

from . import kb
from .drc import require_valid
from .errors import invalid
from .families import get_family
from .mesh import MeshEstimate, fit_to_budget
from .profile import STUDENT, SolverProfile, resolve_profile
from .recommend import recommend
from .schemas import Design, Spec
from .store import Store


@dataclass
class DesignBundle:
    design: Design
    drc: dict[str, Any]
    mesh: MeshEstimate
    changes: list[str] = field(default_factory=list)
    recommendation: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "design": self.design.model_dump(mode="json"),
            "drc": self.drc,
            "mesh": self.mesh.to_dict(),
            "changes": self.changes,
            "recommendation": self.recommendation,
        }

    def summary(self) -> dict[str, Any]:
        d = self.design
        return {
            "name": d.name,
            "family": d.family,
            "substrate": d.substrate.id,
            "board_mm": list(d.board_mm),
            "drc_ok": self.drc["ok"],
            "mesh": self.mesh.to_dict(),
            "changes": self.changes,
            "notes": d.notes,
        }


def create_design(
    spec: Spec,
    *,
    outline: BaseGeometry | None = None,
    family_id: str | None = None,
    scale: float = 1.0,
    match: float = 1.0,
    profile: SolverProfile = STUDENT,
) -> DesignBundle:
    """Pick a family and substrate (recommender unless forced), build, check rules and mesh."""
    rec: dict[str, Any] | None = None
    work_spec = spec
    if family_id is not None:
        fam = get_family(family_id)
        if not fam.supported:
            raise invalid(
                f"{family_id} is not in the supported catalogue (real-HFSS validation failed)",
                "UNSUPPORTED_FAMILY",
                family=family_id,
            )
        work_spec = spec.model_copy(update={"type": fam.type_id})
    cands = recommend(work_spec, outline=outline, limit=0)
    best = next((c for c in cands if c.accepted), None)
    if best is None:  # recommend() raises when none are accepted; defensive
        raise invalid("no candidate satisfies the specification", "SPEC_INFEASIBLE")
    rec = {
        "chosen": best.to_dict(),
        "alternatives": [c.to_dict() for c in cands if c.accepted and c is not best][:3],
    }
    family = get_family(best.family)
    substrate = kb.get_substrate(best.substrate_id).to_substrate(best.h_mm)
    if family.needs_outline and outline is None:
        raise invalid(f"family {family.id} needs an image outline", "OUTLINE_REQUIRED")
    design = family.build(spec, substrate, outline=outline, scale=scale, match=match)
    require_valid(design)
    design, mesh, changes = fit_to_budget(design, profile)
    drc = require_valid(design)
    return DesignBundle(design=design, drc=drc, mesh=mesh, changes=changes, recommendation=rec)


def rebuild_checked(
    design: Design,
    *,
    scale: float | None = None,
    match: float | None = None,
    profile: SolverProfile = STUDENT,
) -> DesignBundle:
    family = get_family(design.family)
    new = family.rebuild(design, scale=scale, match=match)
    require_valid(new)
    new, mesh, changes = fit_to_budget(new, profile)
    return DesignBundle(design=new, drc=require_valid(new), mesh=mesh, changes=changes)


def load_design(path: Path) -> Design:
    try:
        return Design.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        from .errors import not_found

        raise not_found(f"design file not found: {path}", "DESIGN_NOT_FOUND") from None
    except ValueError as exc:
        raise invalid(f"invalid design file {path.name}: {exc}", "BAD_DESIGN") from exc


def save_design(design: Design, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(design.model_dump_json(indent=2), encoding="utf-8")


def apply_state(design: Design, state: str) -> Design:
    """Return `design` with its lumped elements set to a named state."""
    lumped = []
    for el in design.lumped:
        if state not in el.states:
            raise invalid(
                f"{design.name} has no state {state!r} on {el.name}; known: {sorted(el.states)}",
                "UNKNOWN_STATE",
            )
        values = el.states[state]
        lumped.append(
            el.model_copy(
                update={
                    k: float(values.get(k, getattr(el, k)))
                    for k in ("r_ohm", "l_nh", "c_pf", "impedance_ohm_sq")
                }
            )
        )
    return design.model_copy(update={"lumped": lumped, "params": {**design.params, "state": state}})


def submit(
    store: Store,
    design: Design,
    *,
    engine: str,
    farfield: bool = False,
    fine: bool = False,
    session: str | None = None,
    request_id: str | None = None,
    state: str | None = None,
) -> str:
    if state is not None:
        design = apply_state(design, state)
    """Queue a design. Checks rules and the mesh budget first; returns the job id.

    With `request_id`, an existing job is returned unchanged, so a retry never duplicates a
    solve or overwrites its inputs.
    """
    if request_id:
        existing = store.find_job_by_request(request_id)
        if existing is not None:
            return str(existing["id"])
    require_valid(design)
    fitted, _, _ = fit_to_budget(design, resolve_profile())
    job_id = store.create_job(
        name=fitted.name,
        engine=engine,
        farfield=farfield,
        session=session,
        request_id=request_id,
    )
    run_dir = store.run_dir_for(job_id)
    save_design(fitted, run_dir / "design.json")
    (run_dir / "options.json").write_text(json.dumps({"fine": fine}), encoding="utf-8")
    return job_id
