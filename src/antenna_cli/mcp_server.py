"""MCP server over stdio. Each tool is a thin wrapper over `service`, so results match the CLI.

Long operations return immediately with a handle:
* `sim_submit` returns a job id (poll `sim_status`, read `sim_results`).
* `create_start` and `tune_start` launch a background CLI process and return its output
  folder (poll `task_status`).

Errors are returned as `{"ok": false, "error": {...}}` with the same exit codes and
sub-codes the CLI uses, instead of being raised, so agents can branch on them.

Remote use: run over SSH, for example `ssh win-host antenna mcp`. No network port is opened.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Any

from . import __version__, service
from ._proc import cli_cmd
from .errors import AntennaError, invalid
from .store import Store, new_id


def _wrap(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    @wraps(fn)
    def inner(*args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return {"ok": True, **fn(*args, **kwargs)}
        except AntennaError as exc:
            return exc.to_dict()
        except ValueError as exc:
            return invalid(f"invalid input: {exc}", "BAD_INPUT").to_dict()

    return inner


def _spec(**kw: Any) -> dict[str, Any]:
    return {k: v for k, v in kw.items() if v is not None}


def _launch(home: Path, args: list[str], out: Path) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    result = out / "task_result.json"
    cmd = [*cli_cmd(), "--json", "--home", str(home), *args]
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined,unused-ignore]
    with (out / "task.log").open("ab") as log, result.open("wb") as fh:
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            cmd, stdout=fh, stderr=log, stdin=subprocess.DEVNULL, creationflags=flags
        )
    (out / "task.json").write_text(json.dumps({"pid": proc.pid, "args": args}), encoding="utf-8")
    return {"task": str(out), "pid": proc.pid, "poll": "task_status"}


def build_server(home: Path) -> Any:
    from mcp.server.mcpserver import MCPServer

    store = Store(home)
    tasks_root = store.home / "tasks"
    srv = MCPServer(
        name="antenna-cli",
        version=__version__,
        instructions=(
            "Design, check, simulate with Ansys HFSS and tune planar antennas. Every verdict "
            "states pass or fail honestly; report failures to the user as they are."
        ),
    )

    def tool(fn: Callable[..., dict[str, Any]]) -> None:
        srv.tool(name=fn.__name__, description=(fn.__doc__ or "").strip())(_wrap(fn))

    def doctor() -> dict[str, Any]:
        """Check Python, packages, the active HFSS install (full or Student) and running AEDT sessions."""
        return service.doctor()

    def families_list() -> dict[str, Any]:
        """List registered antenna families and their validation/support status."""
        return service.families_list()

    def kb_list(kind: str) -> dict[str, Any]:
        """List knowledge-base entries. kind: substrates, feeds, types or techniques."""
        return service.kb_list(kind)

    def kb_show(kind: str, item_id: str) -> dict[str, Any]:
        """Show one cited knowledge-base entry (kind: substrates, feeds, types or techniques)."""
        return service.kb_show(kind, item_id)

    def explain(
        type_id: str, freq_ghz: float | None = None, substrate: str | None = None
    ) -> dict[str, Any]:
        """Principle, sizing, expected performance, HFSS recipe and evidence for an antenna type; with freq_ghz, also a sized starting design."""
        return service.explain(type_id, freq_ghz=freq_ghz, substrate=substrate)

    def recommend(
        freq_ghz: float,
        bandwidth_mhz: float | None = None,
        size_w_mm: float | None = None,
        size_h_mm: float | None = None,
        substrate: str | None = None,
        type: str | None = None,
        role: str | None = None,
        gain_min_dbi: float | None = None,
        image_path: str | None = None,
    ) -> dict[str, Any]:
        """Rank antenna type and substrate for a spec, with scored reasons and citations."""
        size = (size_w_mm, size_h_mm) if size_w_mm and size_h_mm else None
        spec = _spec(
            freq_ghz=freq_ghz,
            bandwidth_mhz=bandwidth_mhz,
            size_mm=size,
            substrate=substrate,
            type=type,
            role=role,
            gain_min_dbi=gain_min_dbi,
        )
        return service.recommend_for(spec, Path(image_path) if image_path else None)

    def image_trace(
        image_path: str,
        out_path: str,
        role: str = "radiator",
        fab_class: str = "standard",
        keep: str = "largest",
        backend: str = "auto",
        threshold_mode: str = "otsu",
        threshold: int | None = None,
        crop_xyxy_px: list[int] | None = None,
        drop_components: list[int] | None = None,
        grid_size: list[int] | None = None,
        manhattan: bool = False,
        preserve_corners: bool = False,
        keep_islands: bool = False,
        fab_margin_mm: float = 0.0,
        min_iou: float | None = None,
        recipe_path: str | None = None,
    ) -> dict[str, Any]:
        """Trace a PNG/JPG/SVG silhouette or pixel grid into outline JSON and preview PNG."""
        crop = (
            (crop_xyxy_px[0], crop_xyxy_px[1], crop_xyxy_px[2], crop_xyxy_px[3])
            if crop_xyxy_px and len(crop_xyxy_px) == 4
            else None
        )
        grid = (grid_size[0], grid_size[1]) if grid_size and len(grid_size) == 2 else None
        return service.image_trace(
            Path(image_path),
            role=role,
            fab_class=fab_class,
            out=Path(out_path),
            keep=keep,
            backend=backend,
            threshold_mode=threshold_mode,
            threshold=threshold,
            crop_xyxy_px=crop,
            drop_components=tuple(drop_components or ()),
            grid_size=grid,
            manhattan=manhattan,
            preserve_corners=preserve_corners,
            keep_islands=keep_islands,
            fab_margin_mm=fab_margin_mm,
            min_iou=min_iou,
            recipe=Path(recipe_path) if recipe_path else None,
        )

    def synth(family: str, freq_ghz: float, substrate: str = "fr4") -> dict[str, Any]:
        """Closed-form starting dimensions for a family (no HFSS)."""
        return service.synth({"freq_ghz": freq_ghz, "substrate": substrate}, family)

    def design_new(
        freq_ghz: float,
        out_path: str,
        size_w_mm: float | None = None,
        size_h_mm: float | None = None,
        substrate: str | None = None,
        family: str | None = None,
        role: str | None = None,
        bandwidth_mhz: float | None = None,
        image_path: str | None = None,
    ) -> dict[str, Any]:
        """Create a design file (recommender picks family/substrate unless given), run DRC and the active-profile mesh check."""
        size = (size_w_mm, size_h_mm) if size_w_mm and size_h_mm else None
        spec = _spec(
            freq_ghz=freq_ghz,
            size_mm=size,
            substrate=substrate,
            role=role,
            bandwidth_mhz=bandwidth_mhz,
        )
        return service.design_new(
            spec, image=Path(image_path) if image_path else None, family=family, out=Path(out_path)
        )

    def design_validate(design_path: str) -> dict[str, Any]:
        """Run fabrication rules and the active-profile HFSS mesh estimate on a design file."""
        return service.design_validate(Path(design_path))

    def design_show(design_path: str) -> dict[str, Any]:
        """Show a design's parameters, port and mesh estimate."""
        return service.design_show(Path(design_path))

    def sim_submit(
        design_path: str,
        farfield: bool = False,
        request_id: str | None = None,
        state: str | None = None,
    ) -> dict[str, Any]:
        """Queue a design for simulation. Pass request_id for idempotent retries and state for reconfigurable designs."""
        return service.sim_submit(
            store,
            Path(design_path),
            farfield=farfield,
            wait=False,
            request_id=request_id,
            state=state,
        )

    def sim_status(job_id: str) -> dict[str, Any]:
        """State of a job: queued, running, done, failed or cancelled."""
        return service.sim_status(store, job_id)

    def sim_logs(job_id: str, tail: int = 100) -> dict[str, Any]:
        """Last lines of a job log."""
        return service.sim_logs(store, job_id, tail)

    def sim_cancel(job_id: str) -> dict[str, Any]:
        """Cancel a queued job, or request cancellation of a running one (checked between solver phases)."""
        return service.sim_cancel(store, job_id)

    def sim_results(job_id: str) -> dict[str, Any]:
        """Metrics and the pass/fail verdict of a finished job."""
        return service.sim_results(store, job_id)

    def jobs_list(state: str | None = None, limit: int = 20) -> dict[str, Any]:
        """List recent jobs, optionally filtered by state."""
        return service.jobs_list(store, state, limit)

    def runs_list(
        family: str | None = None,
        target_ghz: float | None = None,
        passed: bool | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Search the run history."""
        return service.runs_list(
            store, family=family, target_ghz=target_ghz, passed=passed, limit=limit
        )

    def runs_compare(run_a: str, run_b: str) -> dict[str, Any]:
        """Diff the parameters and metrics of two runs."""
        return service.runs_compare(store, run_a, run_b)

    def runs_best(target_ghz: float, family: str | None = None, limit: int = 5) -> dict[str, Any]:
        """Best stored runs near a target frequency (passed first, then frequency error, then S11)."""
        return service.runs_best(store, target_ghz, family=family, limit=limit)

    def analyze_plot(run_id: str, kind: str = "s11", fmt: str = "png") -> dict[str, Any]:
        """Write a plot of a run: s11, smith, pattern2d or pattern3d. Returns the file path."""
        return service.analyze_plot(store, run_id, kind, None, fmt)

    def create_start(
        freq_ghz: float,
        out_dir: str,
        image_path: str | None = None,
        size_w_mm: float | None = None,
        size_h_mm: float | None = None,
        substrate: str | None = None,
        family: str | None = None,
        role: str | None = None,
        fab_class: str | None = None,
        max_iter: int = 8,
        export_fab: bool = False,
        wall_time_s: float = 3600.0,
    ) -> dict[str, Any]:
        """Start the one-shot pipeline (image -> design -> tune -> report) in the background. Poll task_status."""
        if not 1 <= max_iter <= 50:
            raise invalid("max_iter must be between 1 and 50", "BUDGET_EXCEEDED")
        args = [
            "create",
            "--freq",
            str(freq_ghz),
            "--out",
            out_dir,
            "--max-iter",
            str(max_iter),
            "--wall-time",
            str(wall_time_s),
        ]
        if image_path:
            args += ["--image", image_path]
        if size_w_mm and size_h_mm:
            args += ["--size", f"{size_w_mm}x{size_h_mm}"]
        for flag, val in (
            ("--substrate", substrate),
            ("--family", family),
            ("--role", role),
            ("--fab-class", fab_class),
        ):
            if val:
                args += [flag, val]
        if export_fab:
            args.append("--export-fab")
        task_dir = tasks_root / f"create-{new_id()}"
        return _launch(store.home, args, task_dir)

    def tune_start(
        design_path: str,
        max_iter: int = 8,
        wall_time_s: float = 3600.0,
        farfield: bool = False,
    ) -> dict[str, Any]:
        """Start tuning a design in the background (max_iter 1..50). Poll task_status with the returned task folder."""
        if not 1 <= max_iter <= 50:
            raise invalid("max_iter must be between 1 and 50", "BUDGET_EXCEEDED")
        out = tasks_root / f"tune-{new_id()}"
        args = [
            "tune",
            design_path,
            "--max-iter",
            str(max_iter),
            "--wall-time",
            str(wall_time_s),
        ]
        if farfield:
            args.append("--farfield")
        return _launch(store.home, args, out)

    def sweep_start(
        design_path: str, variables: list[str], wall_time_s: float = 3600.0
    ) -> dict[str, Any]:
        """Start a variable sweep of a design in the background (variables like acli_scale=0.95:1.05:5). Poll task_status."""
        from .engine import parametric

        if not variables:
            raise invalid("at least one variable sweep is required", "BAD_SWEEP")
        parsed = [parametric.parse_sweep(v) for v in variables]
        total = len(parametric.combinations(*parsed))
        if total > 50:
            raise invalid(
                f"sweep has {total} variations; cap is 50 per MCP call",
                "BUDGET_EXCEEDED",
            )
        out = tasks_root / f"sweep-{new_id()}"
        args = ["sweep", design_path, "--wall-time", str(wall_time_s)]
        for var in variables:
            args += ["--var", var]
        return _launch(store.home, args, out)

    def bench_start() -> dict[str, Any]:
        """Start the reference benchmark suite (solver set-up check) in the background. Poll task_status."""
        out = tasks_root / f"bench-{new_id()}"
        return _launch(store.home, ["bench"], out)

    def yield_start(run_id: str, samples: int = 20, min_yield: float = 0.9) -> dict[str, Any]:
        """Start a tolerance/yield study of a completed run in the background (samples 1..50). Poll task_status."""
        if not 1 <= samples <= 50:
            raise invalid("samples must be between 1 and 50", "BUDGET_EXCEEDED")
        out = tasks_root / f"yield-{new_id()}"
        args = [
            "yield",
            "--run",
            run_id,
            "--samples",
            str(samples),
            "--min-yield",
            str(min_yield),
        ]
        return _launch(store.home, args, out)

    def task_status(task: str) -> dict[str, Any]:
        """Status of a background create/tune/sweep/bench/yield task: running, failed, or its final JSON result."""
        folder = Path(task).resolve()
        allowed = tasks_root.resolve()
        if not (folder == allowed or allowed in folder.parents):
            raise invalid(
                f"task path must stay inside {allowed}",
                "PATH_ESCAPE",
            )
        meta = folder / "task.json"
        if not meta.exists():
            raise invalid(f"no task in {task}", "TASK_NOT_FOUND")
        from .jobs import pid_alive

        pid = json.loads(meta.read_text(encoding="utf-8"))["pid"]
        result = folder / "task_result.json"
        text = result.read_text(encoding="utf-8").strip() if result.exists() else ""
        if pid_alive(pid) and not text:
            return {"state": "running", "pid": pid, "poll_after_s": 10}
        if not text:
            log = (
                (folder / "task.log").read_text(encoding="utf-8", errors="replace")[-1500:]
                if (folder / "task.log").exists()
                else ""
            )
            return {"state": "failed", "subcode": "TASK_FAILED", "log_tail": log}
        try:
            parsed = json.loads(text.splitlines()[-1])
        except json.JSONDecodeError:
            log = (
                (folder / "task.log").read_text(encoding="utf-8", errors="replace")[-1500:]
                if (folder / "task.log").exists()
                else ""
            )
            return {"state": "failed", "subcode": "TASK_CRASHED", "log_tail": log}
        return {"state": "finished", "result": parsed}

    def export_fab(run_id: str, out_dir: str, allow_failing: bool = False) -> dict[str, Any]:
        """Write Gerber, DXF, BOM and fabrication notes for a finished run."""
        return service.export_fab_run(
            store,
            run_id,
            Path(out_dir),
            allow_failing=allow_failing,
        )

    def hfss_sessions() -> dict[str, Any]:
        """Running AEDT sessions: pid, gRPC port, Student flag, version, and the run that owns it (if any)."""
        return service.hfss_sessions(store)

    def hfss_cleanup(confirm: bool = False) -> dict[str, Any]:
        """List orphaned AEDT sessions this tool started; with confirm=true, stop them.

        Sessions this tool did not start are never stopped from MCP (use the CLI with --all).
        """
        return service.hfss_cleanup(store, yes=confirm, all_sessions=False)

    def schema_dump() -> dict[str, Any]:
        """Return JSON Schemas for Spec, Design, Metrics, Verdict, ValidationReport and RunManifest."""
        return service.schema_dump()

    def families_test(
        family_id: str, freq_ghz: float = 2.45, substrate: str = "fr4"
    ) -> dict[str, Any]:
        """Run the six type-pack self-checks (SDK, geometry, DRC, mesh) for a family."""
        return service.family_test(family_id, freq_ghz=freq_ghz, substrate=substrate)

    def validate_design(design_path: str) -> dict[str, Any]:
        """Run pre-solve evidence gates on a design file (no AEDT launch)."""
        return service.validate_design(Path(design_path))

    def validate_run(run_id: str) -> dict[str, Any]:
        """Run five-gate evidence validation and manifest check on a completed run."""
        return service.validate_run(store, run_id)

    def manifest_verify(run_id: str) -> dict[str, Any]:
        """Return a run manifest and verify SHA-256 hashes of all stored artifacts."""
        return service.manifest_for_run(store, run_id)

    def compare_measured(run_id: str, measured_path: str) -> dict[str, Any]:
        """Compare a simulated run against a measured VNA Touchstone .s1p file."""
        return service.compare_measured(store, run_id, Path(measured_path))

    def design_drc_map(design_path: str) -> dict[str, Any]:
        """Return spatial DRC bounding-box maps for thin features and narrow gaps."""
        return service.design_drc_map(Path(design_path))

    def report_run(run_id: str, out_path: str) -> dict[str, Any]:
        """Write a standalone Markdown evidence report for a stored run."""
        return service.report_for_run(store, run_id, Path(out_path))

    for fn in (
        doctor,
        schema_dump,
        families_list,
        families_test,
        kb_list,
        kb_show,
        explain,
        recommend,
        image_trace,
        synth,
        design_new,
        design_validate,
        design_drc_map,
        design_show,
        validate_design,
        validate_run,
        manifest_verify,
        compare_measured,
        report_run,
        sim_submit,
        sim_status,
        sim_logs,
        sim_cancel,
        sim_results,
        jobs_list,
        runs_list,
        runs_compare,
        runs_best,
        analyze_plot,
        create_start,
        tune_start,
        yield_start,
        sweep_start,
        bench_start,
        task_status,
        export_fab,
        hfss_sessions,
        hfss_cleanup,
    ):
        tool(fn)
    return srv


def serve(home: Path) -> None:
    try:
        srv = build_server(home)
    except ImportError as exc:
        raise AntennaError(
            "the MCP server needs the mcp package: pip install antenna-cli[mcp]",
            subcode="MISSING_DEPENDENCY",
        ) from exc
    srv.run("stdio")
