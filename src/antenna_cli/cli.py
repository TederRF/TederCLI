"""Command-line interface. Thin adapter over `service`; every command can print JSON."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import click
from pydantic import ValidationError

from . import __version__, service
from .errors import AntennaError, ExitCode, invalid
from .profile import ENV_PROFILE
from .project import PROJECT_FILE
from .schemas import Spec
from .store import Store, default_home, new_id


class AntennaGroup(click.Group):
    """Converts AntennaError and validation errors into stable exit codes."""

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        # Allow `--json` anywhere before `--` so both `tedercli --json doctor`
        # and `tedercli doctor --json` work identically across every subcommand.
        if "--json" in args:
            sep = args.index("--") if "--" in args else len(args)
            idx = args.index("--json")
            if idx < sep:
                args = ["--json", *[a for i, a in enumerate(args) if i != idx]]
        return super().parse_args(ctx, args)

    def invoke(self, ctx: click.Context) -> Any:
        try:
            return super().invoke(ctx)
        except AntennaError as exc:
            _fail(ctx, exc)
        except ValidationError as exc:
            first = exc.errors()[0]
            loc = ".".join(str(p) for p in first.get("loc", ()))
            msg = (
                f"invalid input ({loc}): {first['msg']}"
                if loc
                else f"invalid input: {first['msg']}"
            )
            _fail(
                ctx,
                invalid(
                    msg,
                    "BAD_INPUT",
                    errors=json.loads(exc.json()),
                ),
            )
        except click.ClickException as exc:
            if (ctx.obj or {}).get("json"):
                _fail(
                    ctx,
                    invalid(
                        exc.format_message(),
                        "USAGE_ERROR",
                    ),
                )
            raise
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


def emit(ctx: click.Context, data: dict[str, Any]) -> None:
    obj = ctx.obj or {}
    out = {
        **data,
        "ok": True,
        "schema_version": "2",
        "request_id": obj.get("request_id"),
        "duration_ms": round((time.monotonic() - obj.get("started", time.monotonic())) * 1000, 1),
    }
    if obj.get("json"):
        click.echo(json.dumps(out, default=str))
    else:
        click.echo(json.dumps(out, indent=2, default=str))


def _store(ctx: click.Context) -> Store:
    return Store(Path(ctx.obj["home"]))


def _progress(ctx: click.Context) -> Callable[[str], None] | None:
    """Human-readable progress on stderr; stdout stays a clean JSON envelope."""
    if ctx.obj.get("json") or ctx.obj.get("quiet"):
        return None
    return lambda message: click.echo(message, err=True)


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
        click.option("--fab-class", type=click.Choice(["standard", "advanced", "hobby", "lab"])),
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
    help="state folder (default: $TEDERCLI_HOME or $ANTENNA_HOME or ./.antenna)",
)
@click.option(
    "--profile",
    type=click.Choice(["student", "ansys"], case_sensitive=False),
    default=None,
    help="HFSS installation (default: $TEDERCLI_PROFILE or $ANTENNA_PROFILE, else auto-detect)",
)
@click.option(
    "--no-cache",
    is_flag=True,
    help="force a fresh HFSS solve even if an identical design was solved before",
)
@click.option("--quiet", is_flag=True, help="suppress progress and non-essential messages")
@click.option("--verbose", is_flag=True, help="keep detailed progress on stderr")
@click.option("--no-color", is_flag=True, help="disable colored output (NO_COLOR)")
@click.option("--yes", is_flag=True, help="answer yes to confirmation prompts")
@click.version_option(__version__, prog_name="tedercli")
@click.pass_context
def main(
    ctx: click.Context,
    as_json: bool,
    home: str | None,
    profile: str | None,
    no_cache: bool,
    quiet: bool,
    verbose: bool,
    no_color: bool,
    yes: bool,
) -> None:
    """Image-to-antenna design, tuning and simulation with Ansys HFSS."""
    if profile:
        # The solve worker and the HFSS child process inherit this.
        os.environ[ENV_PROFILE] = profile.lower()
    if no_cache:
        os.environ["ANTENNA_NO_CACHE"] = "1"
    if no_color:
        os.environ["NO_COLOR"] = "1"
    if verbose:
        os.environ["ANTENNA_VERBOSE"] = "1"
    ctx.obj = {
        "json": as_json,
        "home": home or str(default_home()),
        "quiet": quiet,
        "verbose": verbose,
        "yes": yes,
        "request_id": new_id(),
        "started": time.monotonic(),
    }


@main.command()
@click.pass_context
def doctor(ctx: click.Context) -> None:
    """Check Python, packages, the active HFSS install and the environment (read-only)."""
    report = service.doctor()
    emit(ctx, report)
    if not report["ok"]:
        ctx.exit(int(ExitCode.INVALID_INPUT))


@main.command("schema")
@click.pass_context
def schema_cmd(ctx: click.Context) -> None:
    """Print the JSON schemas of the public data models."""
    emit(ctx, service.schema_dump())


@main.command()
@click.option(
    "--out",
    type=click.Path(file_okay=False, path_type=Path),
    default=Path("tedercli-demo"),
    show_default=True,
    help="output folder for the zero-license demo bundle",
)
@click.pass_context
def demo(ctx: click.Context, out: Path) -> None:
    """Create a zero-license pre-solve demo bundle (no Ansys HFSS required)."""
    emit(ctx, service.demo(out))


@main.command()
@spec_options
@click.option("--name", default="antenna", help="project name")
@click.option("--family", default="auto", help="family id, or auto")
@click.option(
    "--out",
    type=click.Path(dir_okay=False, path_type=Path),
    default=str(PROJECT_FILE),
    show_default=True,
)
@click.option("--force", is_flag=True, help="overwrite an existing project file")
@click.pass_context
def init(ctx: click.Context, /, name: str, family: str, out: Path, force: bool, **kw: Any) -> None:
    """Write a validated antenna.yaml project file."""
    emit(
        ctx,
        service.project_init(
            out,
            Spec.model_validate(build_spec(**kw)),
            name=name,
            family=family,
            substrate=kw.get("substrate"),
            force=force,
        ),
    )


@main.command()
@click.option(
    "--config",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=str(PROJECT_FILE),
    show_default=True,
)
@click.option(
    "--farfield/--no-farfield", default=None, help="override the project far-field setting"
)
@click.option("--max-evaluations", type=int, default=None)
@click.option("--wall-time", type=float, default=None, help="seconds")
@click.option("--dry-run", is_flag=True, help="design, DRC and mesh estimate only; no AEDT launch")
@click.pass_context
def run(
    ctx: click.Context,
    config: Path,
    farfield: bool | None,
    max_evaluations: int | None,
    wall_time: float | None,
    dry_run: bool,
) -> None:
    """Run the project pipeline: design -> tune -> validate -> report."""
    result = service.project_run(
        _store(ctx),
        config,
        farfield=farfield,
        max_evaluations=max_evaluations,
        wall_time_s=wall_time,
        progress=_progress(ctx),
        dry_run=dry_run,
    )
    emit(ctx, result)
    if not dry_run and not result["tune"]["passed"]:
        ctx.exit(int(ExitCode.SPEC_NOT_MET))


@main.command()
@click.option(
    "--config",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=str(PROJECT_FILE),
    show_default=True,
)
@click.option("--interval", type=float, default=1.0, show_default=True, help="seconds")
@click.option("--solve", is_flag=True, help="also run one solve on each change (off by default)")
@click.pass_context
def watch(ctx: click.Context, config: Path, interval: float, solve: bool) -> None:
    """Re-run DRC, mesh estimate and preview when the project file changes."""
    try:
        service.watch_project(
            config,
            interval_s=interval,
            solve=solve,
            callback=lambda payload: emit(ctx, payload),
        )
    except KeyboardInterrupt:
        return


# -- families and knowledge base -----------------------------------------------------------------------
@main.group()
def families() -> None:
    """Antenna families (plugins)."""


@families.command("list")
@click.pass_context
def families_list(ctx: click.Context) -> None:
    emit(ctx, service.families_list())


@families.command("test")
@click.argument("family_id")
@click.option("--freq", type=float, default=2.45, show_default=True)
@click.option("--substrate", default="fr4", show_default=True)
@click.pass_context
def families_test(ctx: click.Context, family_id: str, freq: float, substrate: str) -> None:
    """Run the six type-pack self-checks for a family."""
    result = service.family_test(family_id, freq_ghz=freq, substrate=substrate)
    emit(ctx, result)
    if not result["ok"]:
        ctx.exit(int(ExitCode.SPEC_NOT_MET))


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


@main.command()
@click.argument("type_id")
@click.option("--freq", type=float, help="also size a starting design at this frequency (GHz)")
@click.option("--substrate", help="substrate id for the starting design (default fr4)")
@click.pass_context
def explain(ctx: click.Context, type_id: str, freq: float | None, substrate: str | None) -> None:
    """Principle, sizing, expected performance, HFSS recipe and evidence for an antenna type."""
    emit(ctx, service.explain(type_id, freq_ghz=freq, substrate=substrate))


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
    "--fab-class", type=click.Choice(["standard", "advanced", "hobby", "lab"]), default="standard"
)
@click.option("--keep", type=click.Choice(["largest", "all"]), default="largest")
@click.option("--invert", is_flag=True, help="invert foreground/background mask")
@click.option("--threshold", type=int, default=None, help="manual grayscale threshold (0-255)")
@click.option(
    "--threshold-mode",
    type=click.Choice(["otsu", "manual", "adaptive"]),
    default="otsu",
    show_default=True,
    help="use adaptive local threshold for uneven paper/shadow lighting",
)
@click.option("--adaptive-block", type=int, default=31, show_default=True)
@click.option("--adaptive-offset", type=float, default=8.0, show_default=True)
@click.option("--crop", type=str, default=None, help="crop box x0,y0,x1,y1 in pixels")
@click.option(
    "--drop-islands",
    type=str,
    default=None,
    help="comma-separated component IDs to drop before bridging (e.g. 1,2)",
)
@click.option("--grid", type=str, default=None, help="snap pixel antenna to RxC grid (e.g. 12x12)")
@click.option("--manhattan", is_flag=True, help="emit exact axis-aligned rectangles (no bevels)")
@click.option(
    "--preserve-corners",
    is_flag=True,
    help="skip destructive open/close smoothing (collapse collinear points only)",
)
@click.option("--bg", type=click.Choice(["auto", "light", "dark"]), default="auto")
@click.option("--backend", type=click.Choice(["auto", "otsu", "onnx"]), default="auto")
@click.option("--model", "model_name", default="u2netp", show_default=True, help="ONNX model id")
@click.option(
    "--model-path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="local ONNX model file for offline labs",
)
@click.option(
    "--download-model",
    is_flag=True,
    help="allow downloading the optional ONNX model if missing",
)
@click.option("--fab-margin-mm", type=float, default=0.0, help="extra etch margin added to rules")
@click.option(
    "--bridge", "keep_islands", is_flag=True, help="bridge disconnected islands with copper"
)
@click.option("--min-iou", type=float, default=None, help="minimum IoU fidelity floor (0..1)")
@click.option(
    "--recipe",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="EditRecipe JSON exported by the GUI pre-trace editor",
)
@click.option(
    "--out",
    type=click.Path(dir_okay=False, path_type=Path),
    help="write outline.json and a preview PNG",
)
@click.pass_context
def image_trace(
    ctx: click.Context,
    path: Path,
    role: str,
    fab_class: str,
    keep: str,
    invert: bool,
    threshold: int | None,
    threshold_mode: str,
    adaptive_block: int,
    adaptive_offset: float,
    crop: str | None,
    drop_islands: str | None,
    grid: str | None,
    manhattan: bool,
    preserve_corners: bool,
    bg: str,
    backend: str,
    model_name: str,
    model_path: Path | None,
    download_model: bool,
    fab_margin_mm: float,
    keep_islands: bool,
    min_iou: float | None,
    recipe: Path | None,
    out: Path | None,
) -> None:
    """Trace a silhouette or logo into a clean outline."""
    crop_box: tuple[int, int, int, int] | None = None
    if crop:
        parts = [int(p.strip()) for p in crop.split(",") if p.strip()]
        if len(parts) != 4:
            raise invalid("--crop must be x0,y0,x1,y1 in pixels", "BAD_CROP")
        crop_box = (parts[0], parts[1], parts[2], parts[3])
    dropped: tuple[int, ...] = ()
    if drop_islands:
        dropped = tuple(int(p.strip()) for p in drop_islands.split(",") if p.strip())
    grid_sz: tuple[int, int] | None = None
    if grid:
        gp = [int(p.strip()) for p in grid.lower().split("x") if p.strip()]
        if len(gp) != 2:
            raise invalid("--grid must be ROWSxCOLS (e.g. 12x12)", "BAD_GRID")
        grid_sz = (gp[0], gp[1])
    interactive = not bool(ctx.obj.get("json")) and sys.stdin.isatty()
    confirm_fn = (
        (lambda msg: bool(ctx.obj.get("yes")) or click.confirm(msg, default=False))
        if interactive
        else None
    )
    emit(
        ctx,
        service.image_trace(
            path,
            role=role,
            fab_class=fab_class,
            out=out,
            keep=keep,
            invert=invert,
            threshold=threshold,
            threshold_mode=threshold_mode,
            adaptive_block_px=adaptive_block,
            adaptive_offset=adaptive_offset,
            bg=bg,
            backend=backend,
            model_name=model_name,
            model_path=model_path,
            allow_download=download_model or bool(ctx.obj.get("yes")),
            confirm_download=confirm_fn,
            crop_xyxy_px=crop_box,
            drop_components=dropped,
            grid_size=grid_sz,
            manhattan=manhattan,
            preserve_corners=preserve_corners,
            fab_margin_mm=fab_margin_mm,
            keep_islands=keep_islands,
            min_iou=min_iou,
            recipe=recipe,
        ),
    )


@image.group("model")
def image_model() -> None:
    """Manage optional CPU ONNX segmentation models for messy photos."""


@image_model.command("status")
@click.option("--model", "model_name", default="u2netp", show_default=True)
@click.pass_context
def image_model_status(ctx: click.Context, model_name: str) -> None:
    """Show whether an optional ONNX segmentation model is downloaded locally."""
    emit(ctx, service.image_model_status(model_name))


@image_model.command("download")
@click.option("--model", "model_name", default="u2netp", show_default=True)
@click.option(
    "--dest",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="custom folder to cache the model",
)
@click.option("--yes", is_flag=True, help="skip download confirmation prompt")
@click.pass_context
def image_model_download(ctx: click.Context, model_name: str, dest: Path | None, yes: bool) -> None:
    """Download an optional ONNX segmentation model after user confirmation."""
    st = service.image_model_status(model_name)
    if not yes and not bool(ctx.obj.get("yes")):
        if not sys.stdin.isatty():
            raise invalid(
                "confirmation required to download model; pass --yes in non-interactive mode",
                "CONFIRMATION_REQUIRED",
            )
        if not click.confirm(
            f"Download {model_name} (~{st['approx_mb']} MB, {st['license']}) to {st['path']}?",
            default=True,
        ):
            emit(ctx, {"downloaded": False, "model": model_name, "cancelled": True})
            return
    emit(ctx, service.image_model_download(model_name, dest=dest))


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
    """Run fabrication rules and the active HFSS profile mesh estimate. Exit 3 on a violation."""
    emit(ctx, service.design_validate(path))


@design.command("drc-map")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.pass_context
def design_drc_map(ctx: click.Context, path: Path) -> None:
    """Return spatial bounding-box maps for thin features and narrow gaps."""
    emit(ctx, service.design_drc_map(path))


@design.command("show")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.pass_context
def design_show(ctx: click.Context, path: Path) -> None:
    emit(ctx, service.design_show(path))


@main.command()
@click.argument(
    "path", required=False, type=click.Path(exists=True, dir_okay=False, path_type=Path)
)
@click.option("--run", "run_id", help="validate a completed run instead of a design file")
@click.pass_context
def validate(ctx: click.Context, path: Path | None, run_id: str | None) -> None:
    """Run the evidence gates on a design or a completed run (no AEDT launch)."""
    if bool(path) == bool(run_id):
        raise click.UsageError("give a design file, or --run RUN_ID")
    if run_id:
        emit(ctx, service.validate_run(_store(ctx), run_id))
        return
    assert path is not None
    emit(ctx, service.validate_design(path))


@main.command("manifest")
@click.argument("run_id")
@click.pass_context
def manifest_cmd(ctx: click.Context, run_id: str) -> None:
    """Show a run manifest and verify its artifact hashes."""
    emit(ctx, service.manifest_for_run(_store(ctx), run_id))


@main.command()
@click.option("--run-a", help="first run for a run-vs-run comparison")
@click.option("--run-b", help="second run for a run-vs-run comparison")
@click.option("--run", "run_id", help="run for a simulated-vs-measured comparison")
@click.option("--simulated", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--target", type=click.FloatRange(min=0, min_open=True), help="target GHz for a saved trace"
)
@click.option(
    "--measured",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="measured .s1p Touchstone file",
)
@click.option("--band", help="comparison band START:STOP in GHz")
@click.option("--reference-plane", help="shared calibration and simulation reference plane")
@click.option(
    "--out", type=click.Path(dir_okay=False, path_type=Path), help="write a new JSON report"
)
@click.pass_context
def compare(
    ctx: click.Context,
    run_a: str | None,
    run_b: str | None,
    run_id: str | None,
    simulated: Path | None,
    target: float | None,
    measured: Path | None,
    band: str | None,
    reference_plane: str | None,
    out: Path | None,
) -> None:
    """Compare two runs, or a run against measured S-parameters."""
    if (
        run_a
        and run_b
        and not any((run_id, simulated, target, measured, band, reference_plane, out))
    ):
        emit(ctx, service.runs_compare(_store(ctx), run_a, run_b))
        return
    run_input = run_id is not None and simulated is None and target is None
    trace_input = run_id is None and simulated is not None and target is not None
    if measured and not (run_a or run_b) and (run_input or trace_input):
        from .analysis.measurement import compare_traces, parse_band, read_trace

        limits = parse_band(band) if band else None
        if simulated is not None and target is not None:
            report = {
                "simulated": str(simulated),
                "measured": str(measured),
                **compare_traces(
                    read_trace(simulated),
                    read_trace(measured),
                    target=target,
                    band=limits,
                    reference_plane=reference_plane,
                ),
            }
        else:
            assert run_id is not None
            report = service.compare_measured(
                _store(ctx),
                run_id,
                measured,
                band=limits,
                reference_plane=reference_plane,
            )
        if out is not None:
            try:
                with out.open("x", encoding="utf-8") as stream:
                    json.dump(report, stream, indent=2, allow_nan=False)
                    stream.write("\n")
            except OSError as exc:
                raise click.ClickException(f"could not write {out}: {exc}") from exc
        emit(ctx, report)
        return
    raise click.UsageError(
        "use --run-a A --run-b B, --run RUN --measured FILE.s1p, or "
        "--simulated FILE.s1p --target GHZ --measured FILE.s1p"
    )


@main.command("match")
@click.argument("touchstone", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--band", required=True, help="matching band START:STOP in GHz")
@click.option("--q-l", type=click.FloatRange(min=0, min_open=True), default=40, show_default=True)
@click.option("--q-c", type=click.FloatRange(min=0, min_open=True), default=100, show_default=True)
@click.option("--limit", type=click.IntRange(1, 50), default=5, show_default=True)
@click.pass_context
def match_command(
    ctx: click.Context, touchstone: Path, band: str, q_l: float, q_c: float, limit: int
) -> None:
    """Rank finite-Q L networks against a one-port Touchstone file."""
    from .analysis.matching import rank_matches
    from .analysis.measurement import parse_band, read_trace

    emit(ctx, rank_matches(read_trace(touchstone), parse_band(band), q_l=q_l, q_c=q_c, limit=limit))


@main.command("report")
@click.argument("run_id")
@click.option(
    "--out", type=click.Path(dir_okay=False, path_type=Path), required=True, help="Markdown file"
)
@click.pass_context
def report_cmd(ctx: click.Context, run_id: str, out: Path) -> None:
    """Write a standalone evidence report for a run."""
    emit(ctx, service.report_for_run(_store(ctx), run_id, out))


# -- simulation --------------------------------------------------------------------------------------------------------


@main.group()
def sim() -> None:
    """Submit and control simulation jobs (one solver worker, queued)."""


@sim.command("submit")
@click.argument("design_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--farfield", is_flag=True, help="also compute gain and patterns (slower)")
@click.option("--wait", is_flag=True, help="block until the job finishes")
@click.option("--timeout", type=float, default=3600.0)
@click.option("--request-id", help="idempotency key: the same id returns the existing job")
@click.option("--state", help="switch state of a reconfigurable design (e.g. on/off)")
@click.pass_context
def sim_submit(
    ctx: click.Context,
    design_path: Path,
    farfield: bool,
    wait: bool,
    timeout: float,
    request_id: str | None,
    state: str | None,
) -> None:
    emit(
        ctx,
        service.sim_submit(
            _store(ctx),
            design_path,
            farfield=farfield,
            wait=wait,
            timeout=timeout,
            request_id=request_id,
            state=state,
        ),
    )


@sim.command("status")
@click.argument("job_id")
@click.pass_context
def sim_status(ctx: click.Context, job_id: str) -> None:
    emit(ctx, service.sim_status(_store(ctx), job_id))


@sim.command("logs")
@click.argument("job_id")
@click.option("--tail", type=int, default=200)
@click.option("--follow", is_flag=True, help="stream new log lines until the job finishes")
@click.option("--interval", type=float, default=0.5, show_default=True)
@click.pass_context
def sim_logs(ctx: click.Context, job_id: str, tail: int, follow: bool, interval: float) -> None:
    store = _store(ctx)
    if not follow:
        emit(ctx, service.sim_logs(store, job_id, tail))
        return
    seen = 0
    while True:
        lines = store.read_log(job_id, 10000)
        for line in lines[seen:]:
            click.echo(line)
        seen = len(lines)
        job = store.get_job(job_id)
        if job["state"] not in ("queued", "running"):
            break
        time.sleep(max(0.1, interval))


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
@click.option("--limit", type=int, default=5)
@click.pass_context
def runs_best(ctx: click.Context, /, **kw: Any) -> None:
    emit(ctx, service.runs_best(_store(ctx), **kw))


@runs.command("export")
@click.argument("run_id")
@click.option(
    "--out", type=click.Path(file_okay=False, path_type=Path), required=True, help="output folder"
)
@click.pass_context
def runs_export(ctx: click.Context, run_id: str, out: Path) -> None:
    """Copy a run's evidence and artifacts to a portable folder."""
    emit(ctx, service.runs_export(_store(ctx), run_id, out))


@runs.command("replay")
@click.argument("run_id")
@click.option("--wait", is_flag=True)
@click.pass_context
def runs_replay(ctx: click.Context, run_id: str, wait: bool) -> None:
    """Re-run a stored design as a new run; the original is never overwritten."""
    emit(ctx, service.runs_replay(_store(ctx), run_id, wait=wait))


@runs.command("cleanup")
@click.option("--older-than", type=float, default=30.0, help="days; 0 means every run")
@click.option("--yes", is_flag=True, help="actually delete; without it only lists")
@click.pass_context
def runs_cleanup(ctx: click.Context, older_than: float, yes: bool) -> None:
    """List or delete old run directories. Dry run unless --yes is given."""
    emit(
        ctx,
        service.runs_cleanup(
            _store(ctx), older_than_days=older_than, yes=yes or bool(ctx.obj.get("yes"))
        ),
    )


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
@main.command("tune")
@click.argument("design_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--max-iter", type=int, default=8, show_default=True)
@click.option("--wall-time", type=float, default=3600.0, show_default=True, help="seconds")
@click.option(
    "--farfield",
    is_flag=True,
    help="compute gain/efficiency in the final verification solve "
    "(automatic when the spec sets a gain minimum or circular polarization)",
)
@click.pass_context
def tune(
    ctx: click.Context,
    design_path: Path,
    max_iter: int,
    wall_time: float,
    farfield: bool,
) -> None:
    """Tune a design toward its spec. Exit 7 if the spec is not met."""
    res = service.tune_design(
        _store(ctx),
        design_path,
        max_iter=max_iter,
        wall_time_s=wall_time,
        farfield=farfield,
        progress=_progress(ctx),
    )
    emit(ctx, {"result": res})
    if not res["passed"]:
        ctx.exit(int(ExitCode.SPEC_NOT_MET))


@main.command()
@spec_options
@click.option("--image", type=IMAGE, help="PNG, JPG, SVG or outline.json")
@click.option("--family", help="force a family")
@click.option(
    "--out", type=click.Path(file_okay=False, path_type=Path), required=True, help="output folder"
)
@click.option("--max-iter", type=int, default=8, show_default=True)
@click.option("--wall-time", type=float, default=3600.0, show_default=True, help="seconds")
@click.option("--export-fab", is_flag=True, help="write Gerber/DXF/BOM when the design passes")
@click.pass_context
def create(
    ctx: click.Context,
    /,
    image: Path | None,
    family: str | None,
    out: Path,
    max_iter: int,
    wall_time: float,
    export_fab: bool,
    **kw: Any,
) -> None:
    """Image + spec -> design -> tune -> report. Exit 7 if the spec is not met."""
    res = service.create(
        _store(ctx),
        build_spec(**kw),
        image=image,
        out=out,
        family=family,
        max_iter=max_iter,
        wall_time_s=wall_time,
        export=export_fab,
        progress=_progress(ctx),
    )
    emit(ctx, res)
    if not res["tune"]["passed"]:
        ctx.exit(int(ExitCode.SPEC_NOT_MET))


@main.group()
def export() -> None:
    """Export deliverables."""


@export.command("model")
@click.argument("run_id")
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path), required=True)
@click.option("--format", "fmt", type=click.Choice(["step", "sat"]), default="step")
@click.pass_context
def export_model_cmd(ctx: click.Context, run_id: str, out: Path, fmt: str) -> None:
    """Build a run's design in HFSS and export its 3D model."""
    emit(ctx, service.export_model(_store(ctx), run_id, out, fmt))


@export.command("fab")
@click.argument("run_id")
@click.option("--out", type=click.Path(file_okay=False, path_type=Path), required=True)
@click.option("--allow-failing", is_flag=True)
@click.pass_context
def export_fab(ctx: click.Context, run_id: str, out: Path, allow_failing: bool) -> None:
    """Write Gerber, DXF, BOM and fabrication notes for a finished run."""
    emit(
        ctx,
        service.export_fab_run(
            _store(ctx),
            run_id,
            out,
            allow_failing=allow_failing,
        ),
    )


@main.group()
def hfss() -> None:
    """HFSS session helpers."""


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
    """List AEDT sessions (pid, port, licence, owner). Never runs automatically."""
    emit(ctx, service.hfss_cleanup(_store(ctx), yes=yes, all_sessions=all_sessions))


@hfss.command("sessions")
@click.pass_context
def hfss_sessions(ctx: click.Context) -> None:
    """Running AEDT sessions with pid, gRPC port, licence flag, version and owning run."""
    emit(ctx, service.hfss_sessions(_store(ctx)))


@main.command("optimize")
@click.argument("design_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--optimizer",
    type=click.Choice(["auto", "nelder-mead", "optuna"]),
    default="auto",
    show_default=True,
)
@click.option("--max-evaluations", type=int, default=25, show_default=True)
@click.option("--wall-time", type=float, default=3600.0, show_default=True, help="seconds")
@click.option("--farfield", is_flag=True, help="include gain/efficiency in the objective")
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path), help="best design.json")
@click.pass_context
def optimize_cmd(
    ctx: click.Context,
    design_path: Path,
    optimizer: str,
    max_evaluations: int,
    wall_time: float,
    farfield: bool,
    out: Path | None,
) -> None:
    """Optimize every tunable parameter of a family within a solve budget."""
    emit(
        ctx,
        service.optimize_design(
            _store(ctx),
            design_path,
            optimizer=optimizer,
            max_evaluations=max_evaluations,
            wall_time_s=wall_time,
            farfield=farfield,
            out=out,
            progress=_progress(ctx),
        ),
    )


@main.group("array")
def array_group() -> None:
    """Finite arrays from a solved element."""


@array_group.command("build")
@click.argument("run_id")
@click.option("--grid", default="1x4", show_default=True, help="NxM elements")
@click.option("--spacing", type=float, help="element pitch in mm (default 0.5 lambda)")
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path))
@click.pass_context
def array_build_cmd(
    ctx: click.Context, run_id: str, grid: str, spacing: float | None, out: Path | None
) -> None:
    """Copy a run's element into a finite array design with one port per element."""
    emit(
        ctx,
        service.array_build(_store(ctx), run_id, grid=grid, spacing_mm=spacing, out=out),
    )


@main.command("sweep")
@click.argument("design_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--var",
    "var_specs",
    multiple=True,
    required=True,
    help="variable sweep, e.g. acli_scale=0.95:1.05:5 (repeatable)",
)
@click.option("--wall-time", type=float, default=3600.0, show_default=True, help="seconds")
@click.pass_context
def sweep_cmd(
    ctx: click.Context,
    design_path: Path,
    var_specs: tuple[str, ...],
    wall_time: float,
) -> None:
    """Solve one design across HFSS variable values."""
    emit(
        ctx,
        service.sweep(
            _store(ctx),
            design_path,
            var_specs=list(var_specs),
            wall_time_s=wall_time,
            progress=_progress(ctx),
        ),
    )


@main.command("bench")
@click.option("--only", multiple=True, help="case id (repeatable); see --list")
@click.option("--list", "list_only", is_flag=True, help="list the cases and exit")
@click.option("--wall-time", type=float, default=3600.0, show_default=True, help="seconds")
@click.pass_context
def bench_cmd(ctx: click.Context, only: tuple[str, ...], list_only: bool, wall_time: float) -> None:
    """Check the solver set-up on canonical antennas with known answers. Exit 7 on a failure."""
    if list_only:
        emit(ctx, service.bench_cases())
        return
    res = service.bench(
        _store(ctx),
        only=list(only) or None,
        wall_time_s=wall_time,
        progress=_progress(ctx),
    )
    emit(ctx, {"result": res})
    if not res["passed"]:
        ctx.exit(int(ExitCode.SPEC_NOT_MET))


@main.group("import")
def import_group() -> None:
    """Import designs from Gerber/DXF folders."""


@import_group.command("gerber")
@click.argument("directory", type=click.Path(file_okay=False, path_type=Path))
@click.option("--substrate", default="fr4", show_default=True)
@click.option("--freq", type=float, default=2.45, show_default=True)
@click.option("--name")
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path), help="write design.json")
@click.pass_context
def import_gerber_cmd(
    ctx: click.Context,
    directory: Path,
    substrate: str,
    freq: float,
    name: str | None,
    out: Path | None,
) -> None:
    """Import a Gerber folder (our export round-trips exactly via design.json)."""
    emit(
        ctx,
        service.import_gerber(directory, substrate=substrate, freq_ghz=freq, name=name, out=out),
    )


@main.command("yield")
@click.argument(
    "design_path", required=False, type=click.Path(exists=True, dir_okay=False, path_type=Path)
)
@click.option("--run", "run_id", help="study a completed run and attach the result to it")
@click.option("--samples", type=click.IntRange(1, 500), default=20, show_default=True)
@click.option("--er-tol", type=float, default=3.0, show_default=True, help="+/- % permittivity")
@click.option("--h-tol", type=float, default=5.0, show_default=True, help="+/- % thickness")
@click.option("--tand-tol", type=float, default=20.0, show_default=True, help="+/- % loss tangent")
@click.option("--etch", type=float, default=0.025, show_default=True, help="+/- mm edge etch")
@click.option("--min-yield", type=float, default=0.9, show_default=True, help="0-1")
@click.option("--seed", type=int, default=0, show_default=True)
@click.option("--wall-time", type=float, default=7200.0, show_default=True, help="seconds")
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path), help="write JSON here")
@click.pass_context
def yield_cmd(
    ctx: click.Context,
    design_path: Path | None,
    run_id: str | None,
    samples: int,
    er_tol: float,
    h_tol: float,
    tand_tol: float,
    etch: float,
    min_yield: float,
    seed: int,
    wall_time: float,
    out: Path | None,
) -> None:
    """Tolerance/yield study: solve manufacturing variants. Exit 7 below --min-yield."""
    res = service.yield_study(
        _store(ctx),
        design_path=design_path,
        run_id=run_id,
        samples=samples,
        er_pct=er_tol,
        h_pct=h_tol,
        tand_pct=tand_tol,
        etch_mm=etch,
        min_yield=min_yield,
        seed=seed,
        wall_time_s=wall_time,
        out=out,
        progress=_progress(ctx),
    )
    emit(ctx, {"result": res})
    if not res["meets_min_yield"]:
        ctx.exit(int(ExitCode.SPEC_NOT_MET))


@main.command("gui")
def gui_cmd() -> None:
    """Open Antenna Studio, the desktop graphical interface."""
    from .gui import main as gui_main

    gui_main()


@main.command("mcp")
@click.pass_context
def mcp_cmd(ctx: click.Context) -> None:
    """Serve the same capabilities as MCP tools over stdio."""
    from .mcp_server import serve

    serve(Path(ctx.obj["home"]))


if __name__ == "__main__":  # pragma: no cover
    main(sys.argv[1:])
