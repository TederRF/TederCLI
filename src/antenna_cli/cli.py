"""Command-line interface. Thin adapter over `service`; every command can print JSON."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import click
from pydantic import ValidationError

from . import __version__, service
from .errors import AntennaError, ExitCode, invalid
from .store import Store, default_home

FAKE_BANNER = "NOTE: engine 'fake' is a test double; these are NOT simulation results."


class AntennaGroup(click.Group):
    """Converts AntennaError and validation errors into stable exit codes."""

    def invoke(self, ctx: click.Context) -> Any:
        try:
            return super().invoke(ctx)
        except AntennaError as exc:
            _fail(ctx, exc)
        except ValidationError as exc:
            _fail(
                ctx,
                invalid(
                    f"invalid input: {exc.errors()[0]['msg']}",
                    "BAD_INPUT",
                    errors=json.loads(exc.json()),
                ),
            )
        return None


def _fail(ctx: click.Context, exc: AntennaError) -> None:
    obj = ctx.obj or {}
    payload = exc.to_dict()
    if obj.get("json"):
        click.echo(json.dumps(payload))
    else:
        click.echo(f"error [{exc.subcode}]: {exc.message}", err=True)
        if exc.details and not obj.get("quiet"):
            click.echo(json.dumps(exc.details, indent=2, default=str), err=True)
    ctx.exit(int(exc.code))


def emit(ctx: click.Context, data: dict[str, Any], *, fake: bool = False) -> None:
    obj = ctx.obj or {}
    out = {"ok": True, **data}
    if obj.get("json"):
        click.echo(json.dumps(out, default=str))
    else:
        click.echo(json.dumps(out, indent=2, default=str))
        if fake:
            click.echo(FAKE_BANNER, err=True)


def _store(ctx: click.Context) -> Store:
    return Store(Path(ctx.obj["home"]))


def _size(
    _ctx: click.Context, _param: click.Parameter, value: str | None
) -> tuple[float, float] | None:
    if value is None:
        return None
    try:
        w, h = (float(x) for x in value.lower().replace("mm", "").split("x"))
    except ValueError:
        raise click.BadParameter("use WIDTHxHEIGHT in mm, for example 40x40") from None
    return (w, h)


def spec_options(f: Callable[..., Any]) -> Callable[..., Any]:
    opts = [
        click.option(
            "--config",
            "config",
            type=click.Path(exists=True, dir_okay=False, path_type=Path),
            help="JSON spec file; flags override it",
        ),
        click.option("--freq", type=float, help="target frequency in GHz"),
        click.option(
            "--bandwidth", type=float, help="target bandwidth in MHz (0 = single frequency)"
        ),
        click.option("--size", callback=_size, help="board size limit, e.g. 40x40 (mm)"),
        click.option("--substrate", help="substrate id from `kb list substrates`"),
        click.option("--type", "atype", help="antenna type id, or auto"),
        click.option("--role", type=click.Choice(["radiator", "slot", "ground-cut"])),
        click.option("--fab-class", type=click.Choice(["standard", "advanced", "hobby"])),
        click.option("--s11-max", type=float, help="S11 threshold in dB (negative)"),
        click.option("--f0-tol", type=float, help="allowed f0 error in percent"),
        click.option("--gain-min", type=float, help="minimum gain in dBi"),
        click.option("--polarization", type=click.Choice(["linear", "circular"])),
        click.option("--flexible", is_flag=True, default=None, help="require a flexible substrate"),
    ]
    for o in reversed(opts):
        f = o(f)
    return f


def build_spec(**kw: Any) -> dict[str, Any]:
    data: dict[str, Any] = {}
    if kw.get("config"):
        data = json.loads(Path(kw["config"]).read_text(encoding="utf-8"))
    mapping = {
        "freq": "freq_ghz",
        "bandwidth": "bandwidth_mhz",
        "size": "size_mm",
        "substrate": "substrate",
        "atype": "type",
        "role": "role",
        "fab_class": "fab_class",
        "s11_max": "s11_max_db",
        "f0_tol": "f0_tol_pct",
        "gain_min": "gain_min_dbi",
        "polarization": "polarization",
        "flexible": "flexible",
    }
    for key, field in mapping.items():
        if kw.get(key) is not None:
            data[field] = kw[key]
    if "freq_ghz" not in data:
        raise invalid("a target frequency is required (--freq GHZ or --config)", "MISSING_FREQ")
    return data


@click.group(cls=AntennaGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.option("--json", "as_json", is_flag=True, help="machine-readable single-line JSON output")
@click.option(
    "--home",
    type=click.Path(file_okay=False),
    default=None,
    help="state folder (default: $ANTENNA_HOME or ./.antenna)",
)
@click.version_option(__version__, prog_name="antenna")
@click.pass_context
def main(ctx: click.Context, as_json: bool, home: str | None) -> None:
    """Image-to-antenna design, tuning and simulation for HFSS Student."""
    ctx.obj = {"json": as_json, "home": home or str(default_home())}


@main.command()
@click.pass_context
def doctor(ctx: click.Context) -> None:
    """Check Python, packages, HFSS Student and the environment (read-only)."""
    report = service.doctor()
    emit(ctx, report)
    if not report["ok"]:
        ctx.exit(int(ExitCode.INVALID_INPUT))


@main.command("schema")
@click.pass_context
def schema_cmd(ctx: click.Context) -> None:
    """Print the JSON schemas of the public data models."""
    emit(ctx, service.schema_dump())


# -- families and knowledge base -----------------------------------------------------------------------
@main.group()
def families() -> None:
    """Antenna families (plugins)."""


@families.command("list")
@click.pass_context
def families_list(ctx: click.Context) -> None:
    emit(ctx, service.families_list())


@families.command("schema")
@click.argument("family_id")
@click.pass_context
def families_schema(ctx: click.Context, family_id: str) -> None:
    emit(ctx, service.family_schema(family_id))


@main.group()
def kb() -> None:
    """Knowledge base: substrates, feeds, antenna types (all cited)."""


@kb.command("list")
@click.argument("kind", type=click.Choice(["substrates", "feeds", "types", "techniques"]))
@click.pass_context
def kb_list(ctx: click.Context, kind: str) -> None:
    emit(ctx, service.kb_list(kind))


@kb.command("show")
@click.argument("kind", type=click.Choice(["substrates", "feeds", "types", "techniques"]))
@click.argument("item_id")
@click.pass_context
def kb_show(ctx: click.Context, kind: str, item_id: str) -> None:
    emit(ctx, service.kb_show(kind, item_id))


# -- recommend, image, synth -----------------------------------------------------------------------------
IMAGE = click.Path(exists=True, dir_okay=False, path_type=Path)


@main.command()
@spec_options
@click.option("--image", type=IMAGE, help="PNG, JPG, SVG or outline.json")
@click.pass_context
def recommend(ctx: click.Context, /, image: Path | None, **kw: Any) -> None:
    """Rank antenna type and substrate for a spec, with reasons."""
    emit(ctx, service.recommend_for(build_spec(**kw), image))


@main.group()
def image() -> None:
    """Image tracing."""


@image.command("trace")
@click.argument("path", type=IMAGE)
@click.option("--role", type=click.Choice(["radiator", "slot", "ground-cut"]), default="radiator")
@click.option(
    "--fab-class", type=click.Choice(["standard", "advanced", "hobby"]), default="standard"
)
@click.option("--keep", type=click.Choice(["largest", "all"]), default="largest")
@click.option(
    "--out",
    type=click.Path(dir_okay=False, path_type=Path),
    help="write outline.json and a preview PNG",
)
@click.pass_context
def image_trace(
    ctx: click.Context, path: Path, role: str, fab_class: str, keep: str, out: Path | None
) -> None:
    """Trace a silhouette or logo into a clean outline."""
    emit(ctx, service.image_trace(path, role=role, fab_class=fab_class, out=out, keep=keep))


@main.command()
@spec_options
@click.option("--family", required=True, help="closed-form family id (see `families list`)")
@click.pass_context
def synth(ctx: click.Context, /, family: str, **kw: Any) -> None:
    """Analytic starting dimensions for a closed-form family (no HFSS)."""
    emit(ctx, service.synth(build_spec(**kw), family))


# -- designs ------------------------------------------------------------------------------------------------------
@main.group()
def design() -> None:
    """Create, validate and inspect designs."""


@design.command("new")
@spec_options
@click.option("--image", type=IMAGE, help="outline source for image families")
@click.option("--family", help="force a family instead of using the recommender")
@click.option(
    "--out",
    type=click.Path(dir_okay=False, path_type=Path),
    required=True,
    help="design.json to write",
)
@click.pass_context
def design_new(
    ctx: click.Context, /, image: Path | None, family: str | None, out: Path, **kw: Any
) -> None:
    emit(ctx, service.design_new(build_spec(**kw), image=image, family=family, out=out))


@design.command("validate")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.pass_context
def design_validate(ctx: click.Context, path: Path) -> None:
    """Run fabrication rules and the Student mesh estimate. Exit 3 on a violation."""
    emit(ctx, service.design_validate(path))


@design.command("show")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.pass_context
def design_show(ctx: click.Context, path: Path) -> None:
    emit(ctx, service.design_show(path))


# -- simulation --------------------------------------------------------------------------------------------------------
ENGINE = click.option(
    "--engine", type=click.Choice(["hfss", "fake"]), default="hfss", show_default=True
)


@main.group()
def sim() -> None:
    """Submit and control simulation jobs (one solver worker, queued)."""


@sim.command("submit")
@click.argument("design_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@ENGINE
@click.option("--farfield", is_flag=True, help="also compute gain and patterns (slower)")
@click.option("--wait", is_flag=True, help="block until the job finishes")
@click.option("--timeout", type=float, default=3600.0)
@click.pass_context
def sim_submit(
    ctx: click.Context, design_path: Path, engine: str, farfield: bool, wait: bool, timeout: float
) -> None:
    emit(
        ctx,
        service.sim_submit(
            _store(ctx), design_path, engine=engine, farfield=farfield, wait=wait, timeout=timeout
        ),
        fake=engine == "fake",
    )


@sim.command("status")
@click.argument("job_id")
@click.pass_context
def sim_status(ctx: click.Context, job_id: str) -> None:
    emit(ctx, service.sim_status(_store(ctx), job_id))


@sim.command("logs")
@click.argument("job_id")
@click.option("--tail", type=int, default=200)
@click.pass_context
def sim_logs(ctx: click.Context, job_id: str, tail: int) -> None:
    emit(ctx, service.sim_logs(_store(ctx), job_id, tail))


@sim.command("cancel")
@click.argument("job_id")
@click.pass_context
def sim_cancel(ctx: click.Context, job_id: str) -> None:
    emit(ctx, service.sim_cancel(_store(ctx), job_id))


@sim.command("results")
@click.argument("job_id")
@click.pass_context
def sim_results(ctx: click.Context, job_id: str) -> None:
    emit(ctx, service.sim_results(_store(ctx), job_id))


@main.group()
def jobs() -> None:
    """Job queue."""


@jobs.command("list")
@click.option("--state", type=click.Choice(["queued", "running", "done", "failed", "cancelled"]))
@click.option("--limit", type=int, default=50)
@click.pass_context
def jobs_list(ctx: click.Context, state: str | None, limit: int) -> None:
    emit(ctx, service.jobs_list(_store(ctx), state, limit))


@main.command(hidden=True)
@click.option("--once", is_flag=True)
@click.pass_context
def worker(ctx: click.Context, once: bool) -> None:
    """Run the queue worker (started automatically by `sim submit`)."""
    from .jobs import run_worker

    n = run_worker(_store(ctx), once=once)
    emit(ctx, {"processed": n})


# -- history and analysis ----------------------------------------------------------------------------------------
@main.group()
def runs() -> None:
    """Run history (read-only; safe while a job is solving)."""


@runs.command("list")
@click.option("--family")
@click.option("--target", "target_ghz", type=float)
@click.option("--tol", "tol_pct", type=float, default=5.0)
@click.option("--max-s11", "max_s11_db", type=float)
@click.option("--passed/--failed", default=None)
@click.option("--engine")
@click.option("--limit", type=int, default=50)
@click.pass_context
def runs_list(ctx: click.Context, /, **kw: Any) -> None:
    emit(ctx, service.runs_list(_store(ctx), **kw))


@runs.command("show")
@click.argument("run_id")
@click.pass_context
def runs_show(ctx: click.Context, run_id: str) -> None:
    emit(ctx, {"run": service.runs_show(_store(ctx), run_id)})


@runs.command("compare")
@click.argument("run_a")
@click.argument("run_b")
@click.pass_context
def runs_compare(ctx: click.Context, run_a: str, run_b: str) -> None:
    emit(ctx, service.runs_compare(_store(ctx), run_a, run_b))


@runs.command("best")
@click.option("--target", "target_ghz", type=float, required=True)
@click.option("--tol", "tol_pct", type=float, default=5.0)
@click.option("--family")
@click.option("--simulated-only", is_flag=True, help="ignore fake-engine runs")
@click.option("--limit", type=int, default=5)
@click.pass_context
def runs_best(ctx: click.Context, /, **kw: Any) -> None:
    emit(ctx, service.runs_best(_store(ctx), **kw))


@main.group()
def analyze() -> None:
    """Analysis and plots from stored results."""


@analyze.command("metrics")
@click.argument("run_id")
@click.pass_context
def analyze_metrics(ctx: click.Context, run_id: str) -> None:
    emit(ctx, service.analyze_metrics(_store(ctx), run_id))


@analyze.command("plot")
@click.argument("run_id")
@click.option(
    "--kind", type=click.Choice(["s11", "smith", "pattern2d", "pattern3d"]), default="s11"
)
@click.option("--format", "fmt", type=click.Choice(["png", "svg"]), default="png")
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path))
@click.pass_context
def analyze_plot(ctx: click.Context, run_id: str, kind: str, fmt: str, out: Path | None) -> None:
    emit(ctx, service.analyze_plot(_store(ctx), run_id, kind, out, fmt))


# -- tuning and one-shot ----------------------------------------------------------------------------------------
@main.command()
@click.argument("design_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@ENGINE
@click.option("--max-iter", type=int, default=8, show_default=True)
@click.option("--wall-time", type=float, default=3600.0, show_default=True, help="seconds")
@click.pass_context
def tune(
    ctx: click.Context, design_path: Path, engine: str, max_iter: int, wall_time: float
) -> None:
    """Tune a design toward its spec. Exit 7 if the spec is not met."""
    res = service.tune_design(
        _store(ctx), design_path, engine=engine, max_iter=max_iter, wall_time_s=wall_time
    )
    emit(ctx, {"result": res}, fake=engine == "fake")
    if not res["passed"]:
        ctx.exit(int(ExitCode.SPEC_NOT_MET))


@main.command()
@spec_options
@click.option("--image", type=IMAGE, help="PNG, JPG, SVG or outline.json")
@click.option("--family", help="force a family")
@ENGINE
@click.option(
    "--out", type=click.Path(file_okay=False, path_type=Path), required=True, help="output folder"
)
@click.option("--max-iter", type=int, default=8, show_default=True)
@click.option("--wall-time", type=float, default=3600.0, show_default=True, help="seconds")
@click.option("--export-fab", is_flag=True, help="write Gerber/DXF/BOM when the design passes")
@click.option("--allow-unsimulated", is_flag=True, help="allow fab export from the fake engine")
@click.pass_context
def create(
    ctx: click.Context,
    /,
    image: Path | None,
    family: str | None,
    engine: str,
    out: Path,
    max_iter: int,
    wall_time: float,
    export_fab: bool,
    allow_unsimulated: bool,
    **kw: Any,
) -> None:
    """Image + spec -> design -> tune -> report. Exit 7 if the spec is not met."""
    res = service.create(
        _store(ctx),
        build_spec(**kw),
        image=image,
        engine=engine,
        out=out,
        family=family,
        max_iter=max_iter,
        wall_time_s=wall_time,
        export=export_fab,
        allow_unsimulated=allow_unsimulated,
    )
    emit(ctx, res, fake=engine == "fake")
    if not res["tune"]["passed"]:
        ctx.exit(int(ExitCode.SPEC_NOT_MET))


@main.group()
def export() -> None:
    """Export deliverables."""


@export.command("fab")
@click.argument("run_id")
@click.option("--out", type=click.Path(file_okay=False, path_type=Path), required=True)
@click.option("--allow-unsimulated", is_flag=True)
@click.option("--allow-failing", is_flag=True)
@click.pass_context
def export_fab(
    ctx: click.Context, run_id: str, out: Path, allow_unsimulated: bool, allow_failing: bool
) -> None:
    """Write Gerber, DXF, BOM and fabrication notes for a finished run."""
    emit(
        ctx,
        service.export_fab_run(
            _store(ctx),
            run_id,
            out,
            allow_unsimulated=allow_unsimulated,
            allow_failing=allow_failing,
        ),
    )


@main.group()
def hfss() -> None:
    """HFSS Student session helpers."""


@hfss.command("cleanup")
@click.option(
    "--yes",
    is_flag=True,
    help="stop orphaned AEDT sessions this tool started and remove run-dir locks",
)
@click.option(
    "--all",
    "all_sessions",
    is_flag=True,
    help="with --yes, also stop AEDT sessions this tool did not start",
)
@click.pass_context
def hfss_cleanup(ctx: click.Context, yes: bool, all_sessions: bool) -> None:
    """List AEDT sessions (pid, port, Student, owner). Never runs automatically."""
    emit(ctx, service.hfss_cleanup(_store(ctx), yes=yes, all_sessions=all_sessions))


@hfss.command("sessions")
@click.pass_context
def hfss_sessions(ctx: click.Context) -> None:
    """Running AEDT sessions with pid, gRPC port, Student flag, version and owning run."""
    emit(ctx, service.hfss_sessions(_store(ctx)))


@main.command("mcp")
@click.pass_context
def mcp_cmd(ctx: click.Context) -> None:
    """Serve the same capabilities as MCP tools over stdio."""
    from .mcp_server import serve

    serve(Path(ctx.obj["home"]))


if __name__ == "__main__":  # pragma: no cover
    main(sys.argv[1:])
