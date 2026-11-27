"""Service layer. The CLI and the MCP server are thin adapters over these functions.

Every function takes plain values and returns JSON-serialisable dicts, so both interfaces
produce identical output.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from shapely.geometry.base import BaseGeometry

from . import design as design_mod
from . import kb
from .analysis import preview
from .analysis.history import best_runs, compare_runs
from .analysis.metrics import read_touchstone, s11_db
from .doctor import run_doctor
from .drc import require_valid
from .errors import AntennaError, ExitCode, invalid, not_found
from .families import families, get_family
from .geometry import from_models, to_models
from .image import clean_polygon, fit_to_extent, trace
from .jobs import spawn_worker, wait_for_job
from .mesh import estimate_mesh, fit_to_budget
from .recommend import recommend
from .schemas import Design, FabClass, Metrics, PolygonModel, Spec, Verdict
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
            }
        )
    planned = sorted(t.id for t in kb.types().values() if t.family is None)
    return {"families": out, "planned_not_generated": planned}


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


def schema_dump() -> dict[str, Any]:
    return {
        "Spec": Spec.model_json_schema(),
        "Design": Design.model_json_schema(),
        "Metrics": Metrics.model_json_schema(),
        "Verdict": Verdict.model_json_schema(),
    }


# -- recommendation, tracing, synthesis -------------------------------------------------------------
def recommend_for(spec: dict[str, Any] | Spec, image: Path | None = None) -> dict[str, Any]:
    s = _spec(spec)
    outline = load_outline(image) if image else None
    cands = recommend(s, outline=outline, limit=5)
    return {"spec": s.model_dump(mode="json"), "candidates": [c.to_dict() for c in cands]}


def image_trace(
    image: Path,
    *,
    role: str = "radiator",
    fab_class: str = "standard",
    out: Path | None = None,
    keep: str = "largest",
) -> dict[str, Any]:
    res = trace(image, keep=keep)
    fc = FabClass(fab_class)
    preview_geom = fit_to_extent(res.geometry, OUTLINE_PREVIEW_EXTENT_MM)
    cleaned, clean_report = clean_polygon(preview_geom, fc)
    result: dict[str, Any] = {
        "role": role,
        "fab_class": fab_class,
        "aspect": round(res.width / res.height, 4),
        "trace": res.report,
        "clean_at_20mm": clean_report,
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
    wf = d.params["feed_w_mm"]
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
    bundle = design_mod.create_design(s, outline=outline, family_id=family)
    if out is not None:
        design_mod.save_design(bundle.design, out)
        preview.render_design(bundle.design, out.with_suffix(".preview.png"))
    result = bundle.summary()
    result["recommendation"] = bundle.recommendation
    if out is not None:
        result["design_file"] = str(out)
        result["preview"] = str(out.with_suffix(".preview.png"))
    return result


def design_validate(path: Path) -> dict[str, Any]:
    d = design_mod.load_design(path)
    drc = require_valid(d)
    _, est, changes = fit_to_budget(d)
    return {"design": d.name, "drc": drc, "mesh": est.to_dict(), "mesh_changes": changes}


def design_show(path: Path) -> dict[str, Any]:
    d = design_mod.load_design(path)
    return {
        "name": d.name,
        "family": d.family,
        "substrate": d.substrate.model_dump(mode="json"),
        "board_mm": list(d.board_mm),
        "port": d.port.model_dump(mode="json"),
        "params": {k: v for k, v in d.params.items() if k != "outline"},
        "mesh": estimate_mesh(d).to_dict(),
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
) -> dict[str, Any]:
    d = design_mod.load_design(design_path)
    job_id = design_mod.submit(store, d, engine=engine, farfield=farfield)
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
    store: Store, design_path: Path, *, engine: str, max_iter: int = 8, wall_time_s: float = 3600.0
) -> dict[str, Any]:
    d = design_mod.load_design(design_path)
    result = tune_loop(store, d, engine=engine, max_iter=max_iter, wall_time_s=wall_time_s)
    return result.to_dict()


def create(
    store: Store,
    spec: dict[str, Any] | Spec,
    *,
    image: Path | None,
    engine: str,
    out: Path,
    family: str | None = None,
    max_iter: int = 8,
    wall_time_s: float = 3600.0,
    export: bool = False,
    allow_unsimulated: bool = False,
) -> dict[str, Any]:
    """Image (optional) + spec -> design -> tune -> report (-> fabrication files)."""
    started = time.time()
    s = _spec(spec)
    outline = load_outline(image) if image else None
    bundle = design_mod.create_design(s, outline=outline, family_id=family)
    out.mkdir(parents=True, exist_ok=True)
    design_mod.save_design(bundle.design, out / "design_initial.json")
    preview.render_design(bundle.design, out / "design_initial.png")
    result = tune_loop(
        store, bundle.design, engine=engine, max_iter=max_iter, wall_time_s=wall_time_s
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
            allow_unsimulated=allow_unsimulated,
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
    allow_unsimulated: bool = False,
    allow_failing: bool = False,
) -> dict[str, Any]:
    from .fab import export_fab

    run_dir = store.run_dir_for(run_id)
    if not (run_dir / "design.json").exists():
        raise not_found(f"run {run_id!r} has no design", "RUN_NOT_FOUND")
    d = design_mod.load_design(run_dir / "design.json")
    verdict = Verdict.model_validate_json((run_dir / "verdict.json").read_text(encoding="utf-8"))
    return export_fab(
        d, verdict, run_id, out, allow_unsimulated=allow_unsimulated, allow_failing=allow_failing
    )
