"""Service layer. The CLI and the MCP server are thin adapters over these functions.

Every function takes plain values and returns JSON-serialisable dicts, so both interfaces
produce identical output.
"""

from __future__ import annotations

import json
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from shapely.geometry.base import BaseGeometry

from . import design as design_mod
from . import kb, robustness
from . import manifest as manifest_mod
from . import validation as validation_mod
from .analysis import preview
from .analysis.history import best_runs, compare_runs
from .analysis.metrics import read_touchstone, s11_db
from .doctor import run_doctor
from .drc import diagnose_design, require_valid
from .errors import AntennaError, ExitCode, invalid, not_found
from .families import families, get_family
from .geometry import from_models, to_models
from .image import EditRecipe, clean_polygon, download_model, fit_to_extent, model_status, trace
from .jobs import spawn_worker, wait_for_job
from .mesh import estimate_mesh, fit_to_budget
from .optimize import optimize_design as optimize_design_impl
from .profile import resolve_profile
from .project import (
    artifacts_dir,
    effective_spec,
    load_project,
    project_from_spec,
    save_project,
)
from .recommend import recommend
from .schemas import (
    Design,
    FabClass,
    Metrics,
    PolygonModel,
    RunManifest,
    Spec,
    ValidationReport,
    Verdict,
)
from .store import Store
from .synth import equations as eq
from .tune import tune as tune_loop

OUTLINE_PREVIEW_EXTENT_MM = 20.0


def _spec(data: dict[str, Any] | Spec) -> Spec:
    if isinstance(data, Spec):
        return data
    try:
        return Spec(**data)
    except ValueError as exc:
        raise invalid(f"invalid spec: {exc}", "BAD_SPEC") from exc


def load_outline(path: Path) -> BaseGeometry:
    """Load an outline from an image/SVG (traced) or from an `outline.json` written by `image trace`."""
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return from_models([PolygonModel(**p) for p in data["polygons"]])
        except (OSError, ValueError, KeyError) as exc:
            raise invalid(f"invalid outline file: {exc}", "BAD_OUTLINE") from exc
    return trace(path).geometry


# -- information ------------------------------------------------------------------------------
def doctor() -> dict[str, Any]:
    return run_doctor()


def demo(out: Path) -> dict[str, Any]:
    """Create a zero-license pre-solve demo bundle for researchers and students."""
    spec = Spec(
        freq_ghz=2.45,
        bandwidth_mhz=100.0,
        size_mm=(60.0, 60.0),
        substrate="fr4",
        type="patch-rect",
    )
    bundle = design_mod.create_design(
        spec,
        family_id="patch-rect",
        profile=resolve_profile(),
    )
    out.mkdir(parents=True, exist_ok=True)
    design_path = out / "design.json"
    validation_path = out / "validation.json"
    readme_path = out / "README.md"
    design_mod.save_design(bundle.design, design_path)
    report = validation_mod.design_report(bundle.design, resolve_profile())
    report = report.model_copy(update={"evidence_tier": "unverified"})
    validation_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    readme_path.write_text(
        "# TederCLI Demo Bundle (Pre-Solve Only)\n\n"
        "Generated without launching Ansys HFSS (`evidence_tier: unverified`).\n"
        "Fabrication export is disabled until a real HFSS solve passes.\n\n"
        "Next commands:\n"
        "- `antenna design validate design.json`\n"
        "- `antenna explain patch-rect --freq 2.45`\n"
        "- `antenna sim submit design.json --wait` (requires licensed Windows HFSS)\n",
        encoding="utf-8",
    )
    return {
        "out": str(out),
        "family": bundle.design.family,
        "evidence_tier": "unverified",
        "simulated": False,
        "files": [str(design_path), str(validation_path), str(readme_path)],
        "validation_overall": report.overall,
    }


def kb_list(kind: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "items": [{"id": k, "name": getattr(v, "name", k)} for k, v in kb.collection(kind).items()],
    }


def kb_show(kind: str, item_id: str) -> dict[str, Any]:
    coll = kb.collection(kind)
    if item_id not in coll:
        raise not_found(f"no {kind} entry {item_id!r}", "KB_NOT_FOUND", known=sorted(coll))
    return {"kind": kind, "item": coll[item_id].model_dump(mode="json")}


def families_list() -> dict[str, Any]:
    out = []
    for fid, fam in sorted(families().items()):
        out.append(
            {
                "id": fid,
                "type": fam.type_id,
                "feed": fam.feed_id,
                "needs_outline": fam.needs_outline,
                "supported": fam.supported,
                "experimental": fam.experimental,
            }
        )
    return {"families": out}


def family_schema(family_id: str) -> dict[str, Any]:
    fam = get_family(family_id)
    return {
        "family": family_id,
        "type": fam.type_id,
        "feed": fam.feed_id,
        "needs_outline": fam.needs_outline,
        "knobs": {
            "scale": "multiplies the resonant dimension",
            "match": "multiplies the matching dimension",
        },
        "spec_schema": Spec.model_json_schema(),
    }


#: Typical ranges behind the qualitative KB classes. Guidance for choosing a type, not limits.
BANDWIDTH_CLASS_TYPICAL = {
    "narrow": "about 1-5 % fractional -10 dB bandwidth",
    "narrow_to_medium": "about 3-10 %",
    "medium": "about 10-25 %",
    "wide": "about 25-60 %",
    "very_wide": "above 100 % (multi-octave)",
}
GAIN_CLASS_TYPICAL = {
    "low": "about 0-3 dBi",
    "medium": "about 5-9 dBi",
    "high": "10 dBi or more",
}

#: Default HFSS recipe summary shown by `explain` (v2 designs may override ports/boundaries/lumped).
HFSS_RECIPE = {
    "model": "substrate box, top and bottom copper as finite-conductivity sheets, copper vias, optional lumped RLC/impedance sheets",
    "port": "50 ohm lumped port (or wave/multi-port per design.ports in schema v2)",
    "boundary": "air box at least lambda/4 at lowest swept frequency; radiation, PML, FE-BI and symmetry recipes",
    "adaptive": "adapted at max(f0, upper band edge); delta-S 0.03 coarse, 0.01 for verification",
    "sweep": "interpolating sweep from 0.6 f0 to 1.4 f_high (1.15 f_high for lower-edge designs)",
    "far_field": "infinite sphere, theta 0-180 step 5, phi 0-360 step 10, only with --farfield",
}


def explain(
    type_id: str, *, freq_ghz: float | None = None, substrate: str | None = None
) -> dict[str, Any]:
    """Principle, sizing, expected characteristics, recipe and evidence for one antenna type.

    With `freq_ghz`, also returns closed-form starting dimensions and the mesh estimate.
    """
    t = kb.get_type(type_id)
    fam = families().get(t.family) if t.family else None
    techniques = [
        {"id": x.id, "name": x.name, "purpose": x.purpose, "effect": x.effect, "source": x.source}
        for x in kb.techniques().values()
        if t.family and t.family in x.families
    ]
    out: dict[str, Any] = {
        "type": t.id,
        "name": t.name,
        "family": t.family,
        "generated": fam is not None,
        "supported": t.supported and (fam.supported if fam else False),
        "support_note": t.support_note,
        "principle": t.principle,
        "sizing": t.sizing,
        "characteristics": {
            "polarization": t.polarization,
            "pattern": t.pattern,
            "ground": t.ground,
            "size_wavelengths": t.size_wavelengths,
            "bandwidth_class": t.bandwidth_class,
            "bandwidth_typical": BANDWIDTH_CLASS_TYPICAL.get(t.bandwidth_class, "not stated"),
            "gain_class": t.gain_class,
            "gain_typical": GAIN_CLASS_TYPICAL.get(t.gain_class, "not stated"),
            "substrate_h_over_lambda": [
                t.min_substrate_h_over_lambda,
                t.max_substrate_h_over_lambda,
            ],
        },
        "feed": fam.feed_id if fam else None,
        "techniques": techniques,
        "simulation_recipe": HFSS_RECIPE if fam else None,
        "evidence": t.evidence,
        "pros": t.pros,
        "cons": t.cons,
        "source": t.source,
    }
    if freq_ghz is not None and fam is not None and not fam.needs_outline:
        start = synth({"freq_ghz": freq_ghz, "substrate": substrate or "fr4"}, fam.id)
        d = fam.build(
            Spec(freq_ghz=freq_ghz, substrate=substrate or "fr4"),
            kb.get_substrate(substrate or "fr4").to_substrate(),
        )
        start["mesh_estimate"] = estimate_mesh(d, resolve_profile()).to_dict()
        out["starting_design"] = start
    elif freq_ghz is not None:
        out["starting_design"] = None
        out["starting_design_note"] = (
            "needs an image outline (use `design new --image`)"
            if fam is not None
            else "this type is not generated by the tool"
        )
    return out


def schema_dump() -> dict[str, Any]:
    return {
        "Spec": Spec.model_json_schema(),
        "Design": Design.model_json_schema(),
        "Metrics": Metrics.model_json_schema(),
        "Verdict": Verdict.model_json_schema(),
        "ValidationReport": ValidationReport.model_json_schema(),
        "RunManifest": RunManifest.model_json_schema(),
    }


# -- recommendation, tracing, synthesis -------------------------------------------------------------
def recommend_for(spec: dict[str, Any] | Spec, image: Path | None = None) -> dict[str, Any]:
    s = _spec(spec)
    outline = load_outline(image) if image else None
    cands = recommend(s, outline=outline, limit=5)
    return {"spec": s.model_dump(mode="json"), "candidates": [c.to_dict() for c in cands]}


def image_model_status(model: str = "u2netp") -> dict[str, Any]:
    return model_status(model)


def image_model_download(
    model: str = "u2netp",
    *,
    dest: Path | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    return download_model(model, dest=dest, progress=progress)


def image_trace(
    image: Path,
    *,
    role: str = "radiator",
    fab_class: str = "standard",
    out: Path | None = None,
    keep: str = "largest",
    invert: bool = False,
    threshold: int | None = None,
    threshold_mode: str = "otsu",
    adaptive_block_px: int = 31,
    adaptive_offset: float = 8.0,
    bg: str = "auto",
    backend: str = "auto",
    model_name: str = "u2netp",
    model_path: Path | None = None,
    allow_download: bool = False,
    confirm_download: Callable[[str], bool] | None = None,
    crop_xyxy_px: tuple[int, int, int, int] | None = None,
    drop_components: tuple[int, ...] = (),
    grid_size: tuple[int, int] | None = None,
    manhattan: bool = False,
    preserve_corners: bool = False,
    fab_margin_mm: float = 0.0,
    keep_islands: bool = False,
    min_iou: float | None = None,
    recipe: Path | None = None,
) -> dict[str, Any]:
    if recipe is not None:
        r = EditRecipe.from_json(recipe.read_text(encoding="utf-8"))
        crop_xyxy_px = r.crop_xyxy_px if crop_xyxy_px is None else crop_xyxy_px
        threshold_mode = r.threshold_mode if threshold_mode == "otsu" else threshold_mode
        threshold = r.threshold if threshold is None else threshold
        adaptive_block_px = r.adaptive_block_px
        adaptive_offset = r.adaptive_offset
        bg = r.bg if bg == "auto" else bg
        invert = invert or r.invert
        keep = r.keep if keep == "largest" else keep
        drop_components = drop_components or r.drop_components
        if grid_size is None and r.grid_rows and r.grid_cols:
            grid_size = (r.grid_rows, r.grid_cols)
        manhattan = manhattan or (r.route == "grid")
        preserve_corners = preserve_corners or r.preserve_corners
        keep_islands = keep_islands or r.bridge
    res = trace(
        image,
        keep=keep,
        invert=invert,
        threshold=threshold,
        threshold_mode=threshold_mode,
        adaptive_block_px=adaptive_block_px,
        adaptive_offset=adaptive_offset,
        bg=bg,
        backend=backend,
        model_name=model_name,
        model_path=model_path,
        allow_download=allow_download,
        confirm_download=confirm_download,
        crop_xyxy_px=crop_xyxy_px,
        drop_components=drop_components,
        grid_size=grid_size,
        manhattan=manhattan,
    )
    fc = FabClass(fab_class)
    preview_geom = fit_to_extent(res.geometry, OUTLINE_PREVIEW_EXTENT_MM)
    cleaned, clean_report = clean_polygon(
        preview_geom,
        fc,
        fab_margin_mm=fab_margin_mm,
        keep_islands=keep_islands,
        min_iou=min_iou,
        preserve_corners=preserve_corners,
    )
    result: dict[str, Any] = {
        "role": role,
        "fab_class": fab_class,
        "aspect": round(res.width / res.height, 4),
        "trace": res.report,
        "clean_at_20mm": clean_report,
        "fidelity": clean_report.get("fidelity", {}),
    }
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        norm = fit_to_extent(res.geometry, 1000.0)  # unit-free storage at high resolution
        out.write_text(
            json.dumps(
                {
                    "schema_version": "1",
                    "role": role,
                    "polygons": [m.model_dump(mode="json") for m in to_models(norm)],
                    "trace": res.report,
                }
            ),
            encoding="utf-8",
        )
        png = out.with_suffix(".preview.png")
        preview.render_outline(cleaned, png)
        result["outline"] = str(out)
        result["preview"] = str(png)
    return result


def synth(spec: dict[str, Any] | Spec, family: str) -> dict[str, Any]:
    s = _spec(spec)
    fam = get_family(family)
    sub_id = s.substrate or "fr4"
    sub = kb.get_substrate(sub_id)
    if fam.needs_outline:
        raise invalid(
            "synth needs a closed-form family; use `design new --image` for image families",
            "OUTLINE_FAMILY",
        )
    s_free = s.model_copy(update={"size_mm": None})
    d = fam.build(s_free, sub.to_substrate())
    wf = float(d.params.get("feed_w_mm", d.port.width_mm))
    return {
        "family": family,
        "substrate": sub_id,
        "board_mm": list(d.board_mm),
        "dimensions_mm": {k: round(v, 4) for k, v in d.params.items() if isinstance(v, float)},
        "feed": {
            "z0_check_ohm": round(eq.microstrip_z0(d.substrate.er, wf, d.substrate.h_mm), 2),
            "width_mm": round(wf, 4),
        },
        "warnings": d.notes,
        "note": "analytic starting point; use `antenna tune` to converge in HFSS",
    }


# -- designs ------------------------------------------------------------------------------------------
def design_new(
    spec: dict[str, Any] | Spec,
    *,
    image: Path | None = None,
    family: str | None = None,
    out: Path | None = None,
) -> dict[str, Any]:
    s = _spec(spec)
    outline = load_outline(image) if image else None
    bundle = design_mod.create_design(
        s, outline=outline, family_id=family, profile=resolve_profile()
    )
    if out is not None:
        design_mod.save_design(bundle.design, out)
        preview.render_design(bundle.design, out.with_suffix(".preview.png"))
    result = bundle.summary()
    result["recommendation"] = bundle.recommendation
    if out is not None:
        result["design_file"] = str(out)
        result["preview"] = str(out.with_suffix(".preview.png"))
    return result


def design_drc_map(path: Path) -> dict[str, Any]:
    """Return spatial DRC bounding-box maps for thin features and narrow gaps."""
    d = design_mod.load_design(path)
    diag = diagnose_design(d)
    drc_ok = bool(diag.pop("ok", False))
    return {"design": d.name, "drc_ok": drc_ok, **diag}


def design_validate(path: Path) -> dict[str, Any]:
    d = design_mod.load_design(path)
    profile = resolve_profile()
    drc = require_valid(d)
    _, est, changes = fit_to_budget(d, profile)
    report = validation_mod.design_report(d, profile)
    return {
        "design": d.name,
        "drc": drc,
        "mesh": est.to_dict(),
        "mesh_changes": changes,
        "validation": report.model_dump(mode="json"),
    }


def project_init(
    path: Path,
    spec: Spec,
    *,
    name: str = "antenna",
    family: str = "auto",
    substrate: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Write a validated `antenna.yaml`; refuses to overwrite without `force`."""
    if path.exists() and not force:
        raise invalid(f"{path.name} already exists; use --force", "PROJECT_EXISTS")
    project = project_from_spec(spec, name=name, family=family, substrate=substrate)
    save_project(project, path)
    return {"path": str(path), "project": project.model_dump(mode="json")}


def project_run(
    store: Store,
    path: Path,
    *,
    engine: str | None = None,
    profile: str | None = None,
    farfield: bool | None = None,
    max_evaluations: int | None = None,
    wall_time_s: float | None = None,
    progress: Callable[[str], None] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Execute the project pipeline: spec -> design -> tune -> validate -> report/export."""
    project = load_project(path)
    profile_name = profile or (None if project.solver.profile == "auto" else project.solver.profile)
    profile_obj = resolve_profile(profile_name)
    spec = effective_spec(project)
    family = project.selection.family
    if family == "auto" and project.selection.type != "auto":
        family = project.selection.type
    bundle = design_mod.create_design(
        spec, family_id=None if family == "auto" else family, profile=profile_obj
    )
    if dry_run:
        return {
            "project": project.project,
            "dry_run": True,
            "design": bundle.summary(),
            "recommendation": bundle.recommendation,
            "validation": validation_mod.design_report(bundle.design, profile_obj).model_dump(
                mode="json"
            ),
        }
    engine_name = engine or project.solver.engine
    if project.optimization.enabled:
        max_iter = max_evaluations or project.optimization.max_evaluations
    else:
        max_iter = 1
    wall = wall_time_s or project.optimization.wall_time_s
    result = tune_loop(
        store,
        bundle.design,
        engine=engine_name,
        max_iter=max_iter,
        wall_time_s=wall,
        farfield=project.solver.farfield if farfield is None else farfield,
        profile=profile_obj,
        progress=progress,
    )
    summary: dict[str, Any] = {
        "project": project.project,
        "design": bundle.summary(),
        "recommendation": bundle.recommendation,
        "tune": result.to_dict(),
    }
    out_dir: Path | None = None
    if result.best_job_id:
        out_dir = artifacts_dir(path, project) / result.best_job_id
        runs_export(store, result.best_job_id, out_dir)
        summary["run_id"] = result.best_job_id
        summary["out"] = str(out_dir)
        summary["validation"] = validate_run(store, result.best_job_id)["validation"]
        summary["report"] = report_for_run(store, result.best_job_id, out_dir / "REPORT.md")
        manifest = manifest_mod.read_manifest(store.run_dir_for(result.best_job_id))
        if manifest is not None:
            (path.parent / "antenna.lock.json").write_text(
                json.dumps(
                    {
                        "project": project.project,
                        "run_id": result.best_job_id,
                        "design_hash": manifest.design_hash,
                        "spec_hash": manifest.spec_hash,
                        "engine": manifest.engine,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        if (
            project.fabrication.export_on_pass
            and result.passed
            and result.best_design is not None
            and result.verdict is not None
        ):
            from .fab import export_fab

            summary["fab"] = export_fab(
                result.best_design,
                result.verdict,
                result.best_job_id,
                out_dir / "fab",
                allow_failing=False,
            )
    return summary


def watch_project(
    path: Path,
    *,
    interval_s: float = 1.0,
    solve: bool = False,
    max_iterations: int | None = None,
    callback: Callable[[dict[str, Any]], None],
) -> dict[str, Any]:
    """Re-run validation/preview on project-file changes. Solves only when `solve=True`."""
    project = load_project(path)
    seen = path.stat().st_mtime
    iterations = 0

    def run_once() -> dict[str, Any]:
        if solve:
            return project_run(
                Store(None),
                path,
                max_evaluations=1,
                wall_time_s=project.optimization.wall_time_s,
            )
        design = design_mod.create_design(
            effective_spec(project),
            family_id=None if project.selection.family == "auto" else project.selection.family,
            profile=resolve_profile(),
        ).design
        preview_path = path.parent / f"{design.name}.preview.png"
        preview.render_design(design, preview_path)
        result = design_validate_preview(design)
        result["preview"] = str(preview_path)
        return result

    callback(run_once())
    iterations += 1
    while max_iterations is None or iterations < max_iterations:
        time.sleep(interval_s)
        mtime = path.stat().st_mtime
        if mtime == seen:
            continue
        seen = mtime
        project = load_project(path)
        callback(run_once())
        iterations += 1
    return {"iterations": iterations, "project": project.project, "file": str(path)}


def design_validate_preview(design: Design) -> dict[str, Any]:
    profile = resolve_profile()
    return {
        "design": design.name,
        "drc": require_valid(design),
        "mesh": estimate_mesh(design, profile).to_dict(),
        "validation": validation_mod.design_report(design, profile).model_dump(mode="json"),
    }


def family_test(
    family_id: str, *, freq_ghz: float = 2.45, substrate: str = "fr4"
) -> dict[str, Any]:
    """Run the six type-pack self-checks for a family (SDK, geometry, DRC, mesh)."""
    from shapely.geometry import Point

    from . import sdk

    fam = get_family(family_id)
    sub = kb.get_substrate(substrate).to_substrate()
    spec = Spec(freq_ghz=freq_ghz, substrate=substrate)
    checks: list[dict[str, Any]] = []
    try:
        entry = kb.get_type(fam.type_id)
        checks.append(
            {
                "id": "knowledge",
                "passed": True,
                "source": entry.source,
                "family_mapping": entry.family,
            }
        )
    except AntennaError:
        checks.append({"id": "knowledge", "passed": False, "message": "no knowledge-base entry"})
    try:
        outline = Point(0, 0).buffer(10.0) if fam.needs_outline else None
        data = sdk.build_and_check(fam, spec, sub, outline=outline)
        design = data["design"]
        checks.append({"id": "synthesis", "passed": True, "board_mm": list(design.board_mm)})
        checks.append({"id": "geometry", "passed": bool(data["drc"]["ok"])})
        checks.append({"id": "simulation", "passed": bool(data["mesh"]["within_budget"])})
        f0_model = float(data["f0_model_ghz"])
        checks.append(
            {
                "id": "validation",
                "passed": f0_model > 0 and abs(f0_model - freq_ghz) / freq_ghz < 0.5,
                "f0_model_ghz": f0_model,
            }
        )
        checks.append({"id": "fabrication", "passed": bool(data["drc"]["ok"])})
    except AntennaError as exc:
        checks.append({"id": "synthesis", "passed": False, "message": exc.message})
    ok = fam.supported and all(c["passed"] for c in checks)
    return {
        "family": family_id,
        "supported": fam.supported,
        "api_version": sdk.API_VERSION,
        "checks": checks,
        "ok": ok,
    }


def validate_design(path: Path) -> dict[str, Any]:
    """Full pre-solve evidence report for a design file (no AEDT launch)."""
    d = design_mod.load_design(path)
    report = validation_mod.design_report(d, resolve_profile())
    return {"design": d.name, "validation": report.model_dump(mode="json")}


def validate_run(store: Store, run_id: str) -> dict[str, Any]:
    """Validation report for a completed run; recompute it if an older run lacks it."""
    run_dir = store.run_dir_for(run_id)
    report = validation_mod.read_report(run_dir)
    if report is None:
        design = design_mod.load_design(run_dir / "design.json")
        metrics = Metrics.model_validate_json(
            (run_dir / "metrics.json").read_text(encoding="utf-8")
        )
        verdict = Verdict.model_validate_json(
            (run_dir / "verdict.json").read_text(encoding="utf-8")
        )
        freq, s11 = read_touchstone(run_dir / "results.s1p")
        options = json.loads((run_dir / "options.json").read_text(encoding="utf-8"))
        run = store.get_run(run_id)
        report = validation_mod.build_report(
            run_id=run_id,
            design=design,
            metrics=metrics,
            verdict=verdict,
            freq_ghz=freq,
            s11=s11,
            profile=resolve_profile(),
            fine=bool(options.get("fine")),
            farfield=bool(run["farfield"]),
            tolerance=robustness.read_result(run_dir),
        )
        validation_mod.write_report(run_dir, report)
    return {
        "run_id": run_id,
        "validation": report.model_dump(mode="json"),
        "manifest": manifest_mod.verify_manifest(run_dir),
    }


def bench(
    store: Store,
    *,
    engine: str = "hfss",
    only: list[str] | None = None,
    wall_time_s: float = 3600.0,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run the reference benchmark suite (solver set-up check against closed-form answers)."""
    from . import bench as bench_mod

    return bench_mod.run_bench(
        store, engine=engine, only=only, wall_time_s=wall_time_s, progress=progress
    )


def bench_cases() -> dict[str, Any]:
    from . import bench as bench_mod

    return {"cases": bench_mod.list_cases()}


def sweep(
    store: Store,
    design_path: Path,
    *,
    var_specs: list[str],
    wall_time_s: float = 3600.0,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Solve a design across HFSS variable values, one solve per variation.

    Every variation is stored as its own run with `params["hfss_vars"]`.
    """
    from . import design as design_mod
    from .analysis.metrics import read_touchstone, s11_db
    from .engine import parametric
    from .jobs import wait_for_job
    from .schemas import Metrics, Verdict
    from .store import new_id
    from .tune.loop import _DesktopReuse

    design = design_mod.load_design(design_path)
    try:
        parsed = [parametric.parse_sweep(v) for v in var_specs]
    except ValueError as exc:
        raise invalid(str(exc), "BAD_SWEEP") from exc
    combos = parametric.combinations(*parsed)
    session = new_id()
    say = progress or (lambda _m: None)
    deadline = time.time() + wall_time_s
    rows: list[dict[str, Any]] = []
    reuse = _DesktopReuse("hfss", say)
    reuse.start()
    try:
        for values in combos:
            if time.time() >= deadline:
                break
            candidate = parametric.apply_variables(design, values)
            candidate = candidate.model_copy(
                update={"params": {**candidate.params, "hfss_vars": values}}
            )
            job_id = design_mod.submit(store, candidate, engine="hfss", session=session)
            job = wait_for_job(store, job_id, timeout=max(1.0, deadline - time.time()))
            row: dict[str, Any] = {"vars": values, "run_id": job_id, "state": job["state"]}
            if job["state"] == "done":
                run_dir = Path(job["run_dir"])
                reuse.after_job(run_dir)
                metrics = Metrics.model_validate_json(
                    (run_dir / "metrics.json").read_text(encoding="utf-8")
                )
                verdict = Verdict.model_validate_json(
                    (run_dir / "verdict.json").read_text(encoding="utf-8")
                )
                freq, s11 = read_touchstone(run_dir / "results.s1p")
                row.update(
                    f0_ghz=round(metrics.f0_ghz, 5),
                    s11_at_target_db=round(
                        float(np.interp(design.spec.freq_ghz, freq, s11_db(s11))), 3
                    ),
                    bandwidth_mhz=round(metrics.bandwidth_mhz, 2),
                    passed=verdict.passed,
                )
            rows.append(row)
            say(f"  {values} -> {row.get('f0_ghz')} GHz, {row.get('state')}")
    finally:
        reuse.close()
    return {
        "design": design.name,
        "family": design.family,
        "backend": "per-solve",
        "requested": {k: v for k, v in parsed},
        "variations": rows,
        "completed": sum(1 for r in rows if r["state"] == "done"),
        "note": "one HFSS solve per variation",
    }


def array_build(
    store: Store,
    run_id: str,
    *,
    grid: str = "1x4",
    spacing_mm: float | None = None,
    out: Path | None = None,
) -> dict[str, Any]:
    """Build a finite array from a run's element design and write the array design."""
    from . import arrays as arrays_mod

    nx, ny = arrays_mod.parse_grid(grid)
    run_dir = store.run_dir_for(run_id)
    if not (run_dir / "design.json").is_file():
        raise not_found(f"run {run_id!r} has no design", "RUN_NOT_FOUND")
    element = design_mod.load_design(run_dir / "design.json")
    spacing = (spacing_mm, spacing_mm) if spacing_mm else None
    design = arrays_mod.build_array(element, nx=nx, ny=ny, spacing_mm=spacing)
    target = out or run_dir / f"array_{nx}x{ny}.json"
    design_mod.save_design(design, target)
    return {
        "run_id": run_id,
        "grid": [nx, ny],
        "ports": len(design.all_ports()),
        "board_mm": list(design.board_mm),
        "design": str(target),
        "metadata": arrays_mod.metadata(design),
    }


def import_gerber(
    directory: Path,
    *,
    substrate: str = "fr4",
    freq_ghz: float = 2.45,
    name: str | None = None,
    out: Path | None = None,
) -> dict[str, Any]:
    """Import a Gerber/DXF fab folder into a Design (exact for our own export)."""
    from .fab.import_cad import import_gerber as _import

    design = _import(directory, substrate_id=substrate, freq_ghz=freq_ghz, name=name)
    result: dict[str, Any] = {
        "design": design.name,
        "family": design.family,
        "board_mm": list(design.board_mm),
        "layers": sorted(design.layers),
        "port": design.port.model_dump(mode="json"),
        "notes": design.notes,
    }
    if out is not None:
        from .design import save_design

        save_design(design, out)
        result["file"] = str(out)
    return result


def export_model(store: Store, run_id: str, out: Path, fmt: str = "step") -> dict[str, Any]:
    """Export a run's design as a STEP/SAT model through HFSS."""
    from .engine.hfss import HfssSolver

    run_dir = store.run_dir_for(run_id)
    design = design_mod.load_design(run_dir / "design.json")
    return HfssSolver().export_model(design, out, fmt)


def yield_study(
    store: Store,
    *,
    design_path: Path | None = None,
    run_id: str | None = None,
    engine: str = "hfss",
    samples: int = 20,
    er_pct: float = 3.0,
    h_pct: float = 5.0,
    tand_pct: float = 20.0,
    etch_mm: float = 0.025,
    min_yield: float = robustness.DEFAULT_MIN_YIELD,
    seed: int = 0,
    wall_time_s: float = 7200.0,
    out: Path | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Monte Carlo (Latin hypercube) tolerance study of a design file or a completed run.

    With `run_id`, the result is stored next to the run as `tolerance_yield.json` and the
    run's validation report gets a real `tolerance_yield` check.
    """
    if bool(design_path) == bool(run_id):
        raise invalid("give a design file or --run RUN, not both", "BAD_TARGET")
    run_dir = store.run_dir_for(run_id) if run_id else None
    path = run_dir / "design.json" if run_dir is not None else design_path
    assert path is not None
    design = design_mod.load_design(path)
    summary = robustness.run_yield_study(
        store,
        design,
        engine=engine,
        samples=samples,
        tolerances=robustness.Tolerances(
            er_pct=er_pct, h_pct=h_pct, tand_pct=tand_pct, etch_mm=etch_mm
        ),
        min_yield=min_yield,
        seed=seed,
        wall_time_s=wall_time_s,
        progress=progress,
    )
    if run_dir is not None:
        summary["nominal_run"] = run_id
        summary["file"] = str(robustness.write_result(run_dir, summary))
        assert run_id is not None
        report = ValidationReport.model_validate(validate_run(store, run_id)["validation"])
        report = validation_mod.apply_tolerance(report, summary)
        validation_mod.write_report(run_dir, report)
        summary["validation_overall"] = report.overall
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
        summary["file"] = str(out)
    return summary


def optimize_design(
    store: Store,
    design_path: Path,
    *,
    engine: str = "hfss",
    optimizer: str = "auto",
    max_evaluations: int = 25,
    wall_time_s: float = 3600.0,
    farfield: bool = False,
    out: Path | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """N-parameter optimization over HFSS solves."""
    return optimize_design_impl(
        store,
        design_path,
        engine=engine,
        optimizer=optimizer,
        max_evaluations=max_evaluations,
        wall_time_s=wall_time_s,
        farfield=farfield,
        out=out,
        progress=progress,
    )


def report_for_run(store: Store, run_id: str, out: Path) -> dict[str, Any]:
    """Render a Markdown evidence report for a stored run."""
    from .report import write_run_report

    run_dir = store.run_dir_for(run_id)
    validation = validation_mod.read_report(run_dir)
    if validation is None:
        validation_data = validate_run(store, run_id)["validation"]
        validation = ValidationReport.model_validate(validation_data)
    manifest = manifest_mod.read_manifest(run_dir)
    verified = manifest_mod.verify_manifest(run_dir)
    write_run_report(out, run_dir, validation, manifest, verified)
    return {"run_id": run_id, "out": str(out), "overall": validation.overall}


def manifest_for_run(store: Store, run_id: str) -> dict[str, Any]:
    run_dir = store.run_dir_for(run_id)
    manifest = manifest_mod.read_manifest(run_dir)
    if manifest is None:
        raise not_found(f"run {run_id!r} has no manifest", "MANIFEST_NOT_FOUND")
    return {
        "run_id": run_id,
        "manifest": manifest.model_dump(mode="json"),
        "verify": manifest_mod.verify_manifest(run_dir),
    }


def design_show(path: Path) -> dict[str, Any]:
    d = design_mod.load_design(path)
    return {
        "name": d.name,
        "family": d.family,
        "substrate": d.substrate.model_dump(mode="json"),
        "board_mm": list(d.board_mm),
        "port": d.port.model_dump(mode="json"),
        "params": {k: v for k, v in d.params.items() if k != "outline"},
        "mesh": estimate_mesh(d, resolve_profile()).to_dict(),
        "notes": d.notes,
    }


# -- simulation ---------------------------------------------------------------------------------------
def sim_submit(
    store: Store,
    design_path: Path,
    *,
    engine: str = "hfss",
    farfield: bool = False,
    wait: bool = False,
    timeout: float = 3600.0,
    request_id: str | None = None,
    state: str | None = None,
) -> dict[str, Any]:
    d = design_mod.load_design(design_path)
    job_id = design_mod.submit(
        store, d, engine=engine, farfield=farfield, request_id=request_id, state=state
    )
    if wait:
        job = wait_for_job(store, job_id, timeout)
        return {"job": _job_view(job), "waited": True}
    pid = spawn_worker(store)
    return {
        "job": _job_view(store.get_job(job_id)),
        "worker_started": pid is not None,
        "waited": False,
    }


def _job_view(job: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id",
        "state",
        "name",
        "engine",
        "farfield",
        "created",
        "started",
        "finished",
        "cancel_requested",
        "error",
        "run_dir",
    )
    return {k: job[k] for k in keys}


def sim_status(store: Store, job_id: str) -> dict[str, Any]:
    return {"job": _job_view(store.get_job(job_id))}


def sim_logs(store: Store, job_id: str, tail: int = 200) -> dict[str, Any]:
    store.get_job(job_id)
    return {"job": job_id, "lines": store.read_log(job_id, tail)}


def sim_cancel(store: Store, job_id: str) -> dict[str, Any]:
    return {"job": _job_view(store.request_cancel(job_id))}


def jobs_list(store: Store, state: str | None = None, limit: int = 50) -> dict[str, Any]:
    return {"jobs": [_job_view(j) for j in store.list_jobs(state, limit)]}


def sim_results(store: Store, job_id: str) -> dict[str, Any]:
    job = store.get_job(job_id)
    if job["state"] != "done":
        raise AntennaError(
            f"job {job_id} is {job['state']}; results exist only for finished jobs",
            code=ExitCode.BUSY_OR_CANCELLED
            if job["state"] in ("queued", "running")
            else ExitCode.SOLVER_ERROR,
            subcode=f"JOB_{job['state'].upper()}",
            details={"error": job["error"]},
        )
    run_dir = Path(job["run_dir"])
    metrics = Metrics.model_validate_json((run_dir / "metrics.json").read_text(encoding="utf-8"))
    verdict = Verdict.model_validate_json((run_dir / "verdict.json").read_text(encoding="utf-8"))
    return {
        "run": job_id,
        "metrics": metrics.model_dump(mode="json"),
        "verdict": verdict.model_dump(mode="json"),
        "files": sorted(p.name for p in run_dir.iterdir()),
        "run_dir": str(run_dir),
    }


# -- history and analysis -----------------------------------------------------------------------------
def runs_list(store: Store, **filters: Any) -> dict[str, Any]:
    runs = store.list_runs(**filters)
    keys = (
        "id",
        "family",
        "engine",
        "simulated",
        "passed",
        "freq_ghz",
        "f0_ghz",
        "s11_at_f0_db",
        "bandwidth_mhz",
        "gain_dbi",
        "substrate",
    )
    return {"runs": [{k: r[k] for k in keys} for r in runs]}


def runs_show(store: Store, run_id: str) -> dict[str, Any]:
    r = store.get_run(run_id)
    r["params"] = {k: v for k, v in r["params"].items() if k != "outline"}
    return r


def runs_compare(store: Store, a: str, b: str) -> dict[str, Any]:
    return compare_runs(store, a, b)


def runs_best(store: Store, target_ghz: float, **kw: Any) -> dict[str, Any]:
    return {"target_ghz": target_ghz, "best": best_runs(store, target_ghz=target_ghz, **kw)}


def runs_export(store: Store, run_id: str, out: Path) -> dict[str, Any]:
    """Copy a run's evidence and artifacts to a portable directory."""
    run_dir = store.run_dir_for(run_id)
    if not run_dir.is_dir():
        raise not_found(f"no run {run_id!r}", "RUN_NOT_FOUND")
    out.mkdir(parents=True, exist_ok=True)
    names = set(manifest_mod.ARTIFACT_NAMES) | {
        "manifest.json",
        "manifest.input.json",
        "REPORT.md",
        "tolerance_yield.json",
        "measured_comparison.json",
    }
    for extra in run_dir.iterdir():
        if extra.is_file() and (
            (extra.suffix.lower().startswith(".s") and extra.suffix.lower().endswith("p"))
            or extra.name.startswith("plot_")
        ):
            names.add(extra.name)
    copied = []
    for name in sorted(names):
        src = run_dir / name
        if src.is_file():
            shutil.copy2(src, out / name)
            copied.append(name)
    return {"run_id": run_id, "out": str(out), "files": copied}


def runs_replay(
    store: Store, run_id: str, *, engine: str | None = None, wait: bool = False
) -> dict[str, Any]:
    """Submit a new run from a stored run's design and manifest; never overwrite the original."""
    run_dir = store.run_dir_for(run_id)
    design = design_mod.load_design(run_dir / "design.json")
    manifest = manifest_mod.read_manifest(run_dir)
    request = manifest.request if manifest else {}
    engine = engine or (manifest.engine.get("name") if manifest else None) or "hfss"
    job_id = design_mod.submit(
        store,
        design,
        engine=engine,
        farfield=bool(request.get("farfield", False)),
        fine=bool(request.get("fine", False)),
        session=request.get("session"),
    )
    if wait:
        job = wait_for_job(store, job_id)
        return {"replay_of": run_id, "job": _job_view(job), "waited": True}
    pid = spawn_worker(store)
    return {
        "replay_of": run_id,
        "job": _job_view(store.get_job(job_id)),
        "worker_started": pid is not None,
        "waited": False,
    }


def runs_cleanup(
    store: Store, *, older_than_days: float | None = 30.0, yes: bool = False
) -> dict[str, Any]:
    """List or delete old runs. Deletion only happens with `yes=True`."""
    cutoff = (
        datetime.now(UTC).timestamp() - older_than_days * 86400
        if older_than_days is not None
        else None
    )
    candidates = [
        r for r in store.list_runs(limit=10000) if cutoff is None or r["created"] < cutoff
    ]
    if not yes:
        return {
            "dry_run": True,
            "count": len(candidates),
            "runs": [
                {"id": r["id"], "name": r["name"], "created": r["created"]} for r in candidates
            ],
        }
    deleted = [store.delete_run(r["id"]) for r in candidates]
    return {"dry_run": False, "count": len(deleted), "deleted": deleted}


def compare_measured(store: Store, run_id: str, measured_path: Path) -> dict[str, Any]:
    """Simulated vs measured S11: resonance/bandwidth deltas and RMS error on a common grid."""
    run_dir = store.run_dir_for(run_id)
    f_sim, s_sim = read_touchstone(run_dir / "results.s1p")
    f_meas, s_meas = read_touchstone(measured_path)
    order = np.argsort(f_meas)
    f_meas, s_meas = f_meas[order], s_meas[order]
    s_meas_i = np.interp(f_sim, f_meas, s_meas.real) + 1j * np.interp(f_sim, f_meas, s_meas.imag)
    db_sim = s11_db(s_sim)
    db_meas = s11_db(s_meas_i)
    i_sim, i_meas = int(np.argmin(db_sim)), int(np.argmin(db_meas))
    return {
        "run_id": run_id,
        "measured": str(measured_path),
        "f0_sim_ghz": float(f_sim[i_sim]),
        "f0_measured_ghz": float(f_sim[i_meas]),
        "delta_f0_mhz": float((f_sim[i_sim] - f_sim[i_meas]) * 1000),
        "rms_s11_error_db": float(np.sqrt(np.mean((db_sim - db_meas) ** 2))),
        "points": int(f_sim.size),
        "note": "measured data is interpolated onto the simulated frequency grid",
    }


def analyze_metrics(store: Store, run_id: str) -> dict[str, Any]:
    run = store.get_run(run_id)
    run_dir = store.run_dir_for(run_id)
    freq, s11 = read_touchstone(run_dir / "results.s1p")
    db = s11_db(s11)
    return {
        "run": run_id,
        "engine": run["engine"],
        "simulated": run["simulated"],
        "metrics": run["metrics"],
        "points": len(freq),
        "band_ghz": [float(freq[0]), float(freq[-1])],
        "worst_s11_db": float(db.max()),
    }


def analyze_plot(
    store: Store, run_id: str, kind: str, out: Path | None = None, fmt: str = "png"
) -> dict[str, Any]:
    from .analysis import plots

    run = store.get_run(run_id)
    run_dir = store.run_dir_for(run_id)
    target = out or run_dir / f"plot_{kind}.{fmt}"
    if kind == "s11":
        path = plots.plot_s11(run_dir, target, target_ghz=run["freq_ghz"])
    elif kind == "smith":
        path = plots.plot_smith(run_dir, target)
    elif kind == "pattern2d":
        path = plots.plot_pattern_2d(run_dir, target)
    elif kind == "pattern3d":
        path = plots.plot_pattern_3d(run_dir, target)
    else:
        raise invalid(
            f"unknown plot kind {kind!r}",
            "BAD_PLOT_KIND",
            known=["s11", "smith", "pattern2d", "pattern3d"],
        )
    return {"run": run_id, "kind": kind, "file": str(path), "simulated": run["simulated"]}


# -- tuning and the one-shot pipeline ---------------------------------------------------------------------
def tune_design(
    store: Store,
    design_path: Path,
    *,
    engine: str = "hfss",
    max_iter: int = 8,
    wall_time_s: float = 3600.0,
    farfield: bool = False,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Tune a design. The final verification solve requests the far field when `farfield`
    is set or the spec has a gain or axial-ratio requirement."""
    d = design_mod.load_design(design_path)
    result = tune_loop(
        store,
        d,
        engine=engine,
        max_iter=max_iter,
        wall_time_s=wall_time_s,
        farfield=farfield,
        profile=resolve_profile(),
        progress=progress,
    )
    return result.to_dict()


def create(
    store: Store,
    spec: dict[str, Any] | Spec,
    *,
    image: Path | None,
    image_recipe: EditRecipe | None = None,
    engine: str = "hfss",
    out: Path,
    family: str | None = None,
    max_iter: int = 8,
    wall_time_s: float = 3600.0,
    farfield: bool = False,
    export: bool = False,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Image (optional) + spec -> design -> tune -> report (-> fabrication files)."""
    started = time.time()
    s = _spec(spec)
    if image and image_recipe is not None and image.suffix.lower() != ".json":
        r = image_recipe
        grid_size = (r.grid_rows, r.grid_cols) if (r.grid_rows and r.grid_cols) else None
        outline: BaseGeometry | None = trace(
            image,
            keep=r.keep,
            invert=r.invert,
            threshold=r.threshold,
            threshold_mode=r.threshold_mode,
            adaptive_block_px=r.adaptive_block_px,
            adaptive_offset=r.adaptive_offset,
            bg=r.bg,
            crop_xyxy_px=r.crop_xyxy_px,
            drop_components=r.drop_components,
            grid_size=grid_size,
            manhattan=(r.route == "grid"),
        ).geometry
    else:
        outline = load_outline(image) if image else None
    bundle = design_mod.create_design(
        s, outline=outline, family_id=family, profile=resolve_profile()
    )
    out.mkdir(parents=True, exist_ok=True)
    design_mod.save_design(bundle.design, out / "design_initial.json")
    preview.render_design(bundle.design, out / "design_initial.png")
    result = tune_loop(
        store,
        bundle.design,
        engine=engine,
        max_iter=max_iter,
        wall_time_s=wall_time_s,
        farfield=farfield,
        profile=resolve_profile(),
        progress=progress,
    )
    summary: dict[str, Any] = {
        "design": bundle.summary(),
        "recommendation": bundle.recommendation,
        "tune": result.to_dict(),
        "out": str(out),
        "elapsed_s": round(time.time() - started, 2),
    }
    if result.best_design is not None:
        design_mod.save_design(result.best_design, out / "design_final.json")
        preview.render_design(result.best_design, out / "design_final.png")
    if (
        export
        and result.best_design is not None
        and result.verdict is not None
        and result.best_job_id
    ):
        from .fab import export_fab

        summary["fab"] = export_fab(
            result.best_design,
            result.verdict,
            result.best_job_id,
            out / "fab",
            allow_failing=False,
        )
    from .report import write_report

    write_report(out / "REPORT.md", summary, result.best_design, result.verdict, result.metrics)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    return summary


def hfss_sessions(store: Store) -> dict[str, Any]:
    from .engine.aedt_session import discover_sessions

    owned = owned_sessions(store)
    sessions = discover_sessions()
    for s in sessions:
        s["owned_by_run"] = owned.get(s["pid"])
    return {"sessions": sessions, "count": len(sessions)}


def owned_sessions(store: Store) -> dict[int, str]:
    """AEDT pids launched by this tool, mapped to the run id that launched them."""
    from .engine.aedt_session import read_owned_session

    owned: dict[int, str] = {}
    for run_dir in store.runs_root.iterdir() if store.runs_root.exists() else []:
        rec = read_owned_session(run_dir)
        if rec and rec.get("aedt_pid"):
            owned[int(rec["aedt_pid"])] = run_dir.name
    return owned


def hfss_cleanup(store: Store, *, yes: bool = False, all_sessions: bool = False) -> dict[str, Any]:
    """List AEDT sessions; with `yes`, stop orphaned sessions this tool started.

    Sessions the tool did not start are only stopped with `all_sessions` *and* `yes`,
    because they may be a session the user is working in.
    """
    from .engine.aedt_session import discover_sessions, kill_tree
    from .jobs import worker_active

    if worker_active(store) and store.list_jobs("running", limit=1):
        raise AntennaError(
            "a job is running; cancel it first (`antenna sim cancel <id>`)",
            code=ExitCode.BUSY_OR_CANCELLED,
            subcode="JOB_RUNNING",
        )
    owned = owned_sessions(store)
    sessions = discover_sessions()
    for s in sessions:
        s["owned_by_run"] = owned.get(s["pid"])
    targets = [s for s in sessions if all_sessions or s["owned_by_run"]]
    if not yes:
        return {
            "sessions": sessions,
            "would_stop": targets,
            "stopped": [],
            "dry_run": True,
            "hint": "re-run with --yes to stop sessions this tool started; add --all to include others",
        }
    stopped = [s for s in targets if kill_tree(s["pid"])]
    locks = []
    for lock in store.runs_root.rglob("*.lock"):
        try:
            lock.unlink()
            locks.append(str(lock))
        except OSError:
            pass
    return {"sessions": sessions, "stopped": stopped, "locks_removed": locks, "dry_run": False}


def export_fab_run(
    store: Store,
    run_id: str,
    out: Path,
    *,
    allow_failing: bool = False,
) -> dict[str, Any]:
    from .fab import export_fab

    run_dir = store.run_dir_for(run_id)
    if not (run_dir / "design.json").exists():
        raise not_found(f"run {run_id!r} has no design", "RUN_NOT_FOUND")
    d = design_mod.load_design(run_dir / "design.json")
    verdict = Verdict.model_validate_json((run_dir / "verdict.json").read_text(encoding="utf-8"))
    return export_fab(d, verdict, run_id, out, allow_failing=allow_failing)
