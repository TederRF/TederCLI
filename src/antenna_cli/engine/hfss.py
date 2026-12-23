"""Ansys HFSS engine (PyAEDT 1.9.x), supporting full AEDT 2024 R1+ and HFSS Student.

Two layers:

* `HfssSolver` does the PyAEDT work. It runs inside a dedicated child process
  (`python -m antenna_cli.engine.hfss_runner <run_dir>`), because PyAEDT gRPC calls hold
  the Python GIL: a hung AEDT call cannot be interrupted from a thread in the same process.
* `HfssEngine` is what the job worker calls. It spawns the child, streams its log,
  and enforces cancellation and the wall-time limit by stopping only the child and the
  AEDT process that child launched (recorded in `aedt_session.json`).

Rules enforced:

* Every `Hfss(...)` call passes `version`, `student_version` (from the active profile),
  and `remove_lock=True`; `settings.grpc_secure_mode=False`.
* One writer per project: each job builds a fresh project in its own run directory.
* AEDT sessions the tool did not start are never stopped. If one is running, the job fails
  with `AEDT_RUNNING` unless the user attaches to it with `ANTENNA_AEDT_PID`.
* The design is validated (`validate_simple`, then `validate_full_design`) before solving.
* AEDT message-manager output is saved to `messages.json` and used to classify failures
  (`STUDENT_MESH_LIMIT`, `STUDENT_LICENSE`, `AEDT_CONNECTION_BROKEN`, `ONEDRIVE_LOCK`, ...).
* No value is ever invented: unreadable far-field or mesh statistics stay None.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from .._proc import python_cmd
from ..analysis.metrics import read_touchstone
from ..errors import AntennaError, ExitCode
from ..geometry import from_models
from ..mesh import estimate_mesh, estimate_ram_gb
from ..profile import SolverProfile, resolve_profile
from ..schemas import Design
from . import aedt_session as sess
from .base import Cancelled, Engine, SolveResult
from .parametric import H, point_expr, variable_values

logger = logging.getLogger(__name__)
DESIGN_NAME = "AntennaCLI"
SETUP = "Setup1"
SWEEP = "Sweep1"
SWEEP_POINTS = 281
# Sweep span comes from Spec.sweep_ghz(): 0.6 x target to 1.4 x the highest frequency of interest.
COARSE = {"MaxDeltaS": 0.03, "MaximumPasses": 10, "MinimumPasses": 2}
FINE = {"MaxDeltaS": 0.01, "MaximumPasses": 20, "MinimumPasses": 3}
RESULT_FILE = "solve_result.json"
ERROR_FILE = "solve_error.json"
RUNNER_LOG = "hfss_runner.log"
POLL_S = 1.0
DEFAULT_TIMEOUT_S = 3 * 3600.0


def _hfss_error(message: str, subcode: str = "HFSS_ERROR", **details: Any) -> AntennaError:
    return AntennaError(message, code=ExitCode.SOLVER_ERROR, subcode=subcode, details=details)


def solver_flags(profile: SolverProfile) -> dict[str, Any]:
    """The `Hfss(...)` keyword arguments for this profile, or refuse an unsafe one.

    Student needs `student_version=True` (otherwise the FlexNet `hfss_gui` feature error).
    A full Ansys install must pass `student_version=False`. Both use the requested version
    and `remove_lock=True` so a stale lock cannot hang a run.
    """
    if not (profile.remove_lock and not profile.grpc_secure_mode and profile.version):
        raise _hfss_error(
            f"solver profile {profile.name!r} lacks a required launch setting "
            "(version, remove_lock=True, grpc_secure_mode=False)",
            "PROFILE_FLAGS_MISSING",
        )
    return {
        "version": profile.version,
        "student_version": profile.student_version,
        "remove_lock": True,
    }


# Backwards-compatible name used by older callers and tests.
require_student_flags = solver_flags


def sweep_range(design: Design) -> tuple[float, float]:
    """Swept band in GHz: the spec's band, or a wide-scan override in `params["sweep_ghz"]`."""
    override = design.params.get("sweep_ghz")
    if override:
        lo, hi = (float(v) for v in override)
        if not 0 < lo < hi:
            raise _hfss_error(f"invalid sweep override {override!r}", "BAD_SWEEP")
        return lo, hi
    return design.spec.sweep_ghz()


def remove_run_locks(run_dir: Path) -> list[str]:
    """Delete `.lock` files inside this job's own run directory only."""
    removed = []
    for p in run_dir.rglob("*.lock"):
        try:
            p.unlink()
            removed.append(p.name)
        except OSError:
            pass
    return removed


def _polygons(geom: Any) -> list[Any]:
    if geom.is_empty:
        return []
    return list(geom.geoms) if hasattr(geom, "geoms") else [geom]


def _mm_expr(val: Any) -> Any:
    """Attach explicit mm units to unitless HFSS variable expressions."""
    if isinstance(val, str):
        return f"({val})*1mm"
    return float(val)


def _dedup_ring(coords: list[tuple[float, float]], eps: float = 1e-4) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for x, y in coords:
        if not out or abs(x - out[-1][0]) > eps or abs(y - out[-1][1]) > eps:
            out.append((float(x), float(y)))
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) <= eps and abs(out[0][1] - out[-1][1]) <= eps:
        out.pop()
    return out


def _sheet(
    modeler: Any, poly: Any, z: Any, name: str, expr: tuple[float, float] | None = None
) -> Any:
    """Covered polyline sheet for a shapely polygon, with holes subtracted.

    With `expr=(cx, cy)`, x/y are written as HFSS expressions scaling about that point
    (F4 parametric geometry); z may be an HFSS variable expression.
    """
    coords = _dedup_ring(list(poly.exterior.coords)[:-1])
    if expr:
        pts = [
            [
                _mm_expr(point_expr(x, y, *expr)[0]),
                _mm_expr(point_expr(x, y, *expr)[1]),
                _mm_expr(z),
            ]
            for x, y in coords
        ]
    else:
        pts = [[float(x), float(y), _mm_expr(z)] for x, y in coords]
    obj = modeler.create_polyline(pts, cover_surface=True, close_surface=True, name=name)
    if not obj:
        raise _hfss_error(f"failed to create sheet {name}", "GEOMETRY_FAILED")
    holes = []
    for k, ring in enumerate(poly.interiors):
        rcoords = _dedup_ring(list(ring.coords)[:-1])
        if len(rcoords) < 3:
            continue
        if expr:
            hp = [
                [
                    _mm_expr(point_expr(x, y, *expr)[0]),
                    _mm_expr(point_expr(x, y, *expr)[1]),
                    _mm_expr(z),
                ]
                for x, y in rcoords
            ]
        else:
            hp = [[float(x), float(y), _mm_expr(z)] for x, y in rcoords]
        try:
            h = modeler.create_polyline(
                hp, cover_surface=True, close_surface=True, name=f"{name}_hole{k}"
            )
        except Exception as exc:
            logger.debug("skipping degenerate hole %s_hole%d: %s", name, k, exc)
            continue
        if h:
            holes.append(h)
    if holes:
        modeler.subtract(obj, holes, keep_originals=False)
    return obj


def _layer(
    modeler: Any,
    design: Design,
    layer: str,
    z: Any,
    name: str,
    expr: tuple[float, float] | None = None,
) -> Any | None:
    polys = _polygons(from_models(design.layers.get(layer, [])))
    if not polys:
        return None
    sheets = [_sheet(modeler, p, z, f"{name}_{i}", expr) for i, p in enumerate(polys)]
    if len(sheets) > 1:
        modeler.unite(sheets, keep_originals=False)
    return modeler.get_object_from_name(sheets[0].name) or sheets[0]


def _parse_mesh_stats(path: Path) -> int | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    # HFSS 2025 R2: "Total number of mesh elements: 1681" followed by a per-solid table.
    m = re.search(r"Total number of mesh elements:\s*(\d+)", text, re.I) or re.search(
        r"\bTotal\s+(\d+)", text
    )
    if m:
        return int(m.group(1))
    # Fallback: sum the "Num Tets" column of the per-solid table.
    rows = re.findall(r"^\s*[^|\n]+\|\s*(\d+)\s*\|", text, re.M)
    return sum(int(x) for x in rows) if rows else None


def _parse_convergence(path: Path) -> float | None:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    vals = []
    for line in lines:
        parts = re.split(r"[|,\s]+", line.strip())
        nums = [p for p in parts if re.fullmatch(r"\d*\.\d+(e-?\d+)?", p)]
        if nums:
            vals.append(float(nums[-1]))
    return vals[-1] if vals else None


def _error_text(app: Any, messages: dict[str, list[str]]) -> str:
    parts = [*messages.get("error", []), *messages.get("fatal", [])]
    logger = getattr(app, "logger", None)
    parts += [str(m) for m in (getattr(logger, "error_messages", None) or [])]
    return "\n".join(parts)


# =============================================================================================
# In-child solver
# =============================================================================================
class HfssSolver:
    """Builds, validates, solves and extracts one design. Runs inside the runner process."""

    def __init__(
        self,
        profile: SolverProfile | None = None,
        parametric: bool = False,
    ) -> None:
        self.profile = profile or resolve_profile()
        #: F4: write geometry/substrate as HFSS variables.
        self.parametric = parametric

    def _set_variables(self, hfss: Any, design: Design) -> None:
        for name, value in variable_values(design).items():
            hfss[name] = value

    def open(self, project: Path, run_dir: Path) -> Any:
        flags = solver_flags(self.profile)
        # Insecure local gRPC with the plain `-grpcsrv <port>` argument: the only form AEDT
        # 2024 R1 accepts. Set PYAEDT_USE_PRE_GRPC_ARGS=False to use PyAEDT's newer form.
        os.environ.setdefault("PYAEDT_USE_PRE_GRPC_ARGS", "True")
        try:
            from ansys.aedt.core import Hfss, settings
        except ImportError as exc:
            raise _hfss_error(
                "PyAEDT is not installed: pip install antenna-cli[hfss]", "MISSING_DEPENDENCY"
            ) from exc
        settings.grpc_secure_mode = self.profile.grpc_secure_mode
        sess.configure_pyaedt()
        attach_pid = os.environ.get("ANTENNA_AEDT_PID")
        attach_ng: bool | None = None
        if attach_pid:
            # PyAEDT filters candidate sessions by version and graphical mode. Pass the target
            # session's own mode, otherwise a non-graphical AEDT we started is not found.
            for s in sess.discover_sessions():
                if s["pid"] == int(attach_pid):
                    attach_ng = bool(s["non_graphical"])
                    break
        if not attach_pid:
            running = sess.discover_sessions()
            if running:
                raise _hfss_error(
                    f"{len(running)} AEDT session(s) already running. This tool starts one; close it, "
                    "attach with ANTENNA_AEDT_PID=<pid>, or stop sessions this tool started with "
                    "`antenna hfss cleanup --yes`",
                    "AEDT_RUNNING",
                    sessions=running,
                )
        try:
            app = Hfss(
                project=str(project),
                design=DESIGN_NAME,
                solution_type="Modal",
                non_graphical=attach_ng if attach_pid else True,
                new_desktop=not attach_pid,
                aedt_process_id=int(attach_pid) if attach_pid else None,
                close_on_exit=False,
                **flags,
            )
        except Exception as exc:
            text = f"{type(exc).__name__}: {exc}"
            raise _hfss_error(
                f"could not start {self.profile.label} {self.profile.version}: {text}",
                sess.classify(text, "LAUNCH_FAILED"),
            ) from exc
        if not attach_pid:
            pid, port = sess.owned_pid_of(app)
            sess.record_owned_session(run_dir, aedt_pid=pid, port=port, runner_pid=os.getpid())
        return app

    def export_model(self, design: Design, out: Path, fmt: str = "step") -> dict[str, Any]:
        """Build the design in HFSS and export its 3D model (STEP or SAT)."""
        fmt = fmt.lower().lstrip(".")
        if fmt not in {"step", "sat"}:
            raise _hfss_error(
                f"unsupported model format {fmt!r}; use step or sat", "BAD_MODEL_FORMAT"
            )
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        app = self.open(out.with_suffix(".aedt"), out.parent)
        try:
            self.build(app, design, fine=False, farfield=False)
            ok = app.export_3d_model(
                file_name=out.stem, file_path=str(out.parent), file_format=f".{fmt}"
            )
            if not ok:
                raise _hfss_error("HFSS model export failed", "EXPORT_FAILED")
            return {"file": str(out), "format": fmt}
        finally:
            app.release_desktop(close_projects=True, close_desktop=True)

    def build(self, hfss: Any, design: Design, *, fine: bool, farfield: bool) -> dict[str, Any]:
        sub = design.substrate
        h: Any = sub.h_mm
        w, hb = design.board_mm
        modeler = hfss.modeler
        modeler.model_units = "mm"
        px, pw = design.port.x_mm, design.port.width_mm
        expr = None
        if self.parametric:
            self._set_variables(hfss, design)
            h = H
            expr = (px, 0.0)
        mat = f"ACLI_{sub.id}"
        if not hfss.materials.exists_material(mat):
            m = hfss.materials.add_material(mat)
            # Design variables cannot be referenced inside project-library materials in AEDT 2024 R1.
            m.permittivity = sub.er
            m.dielectric_loss_tangent = sub.tand
        use_sym = design.boundary.symmetry != "none"
        if use_sym:
            from ..geometry import rect as _rect
            from ..geometry import to_models as _to_models

            clip = _rect(px, -1.0, w + 1.0, hb + 1.0)
            clipped_layers: dict[str, list[Any]] = {}
            for lname, lpolys in design.layers.items():
                if not lpolys:
                    clipped_layers[lname] = []
                else:
                    clipped_layers[lname] = _to_models(from_models(lpolys).intersection(clip))
            design_geom = design.model_copy(update={"layers": clipped_layers})
            sub_x0, sub_w = px, w - px
        else:
            design_geom = design
            sub_x0, sub_w = 0.0, w
        substrate = modeler.create_box(
            [sub_x0, 0, 0], [sub_w, hb, _mm_expr(h)], name="Substrate", material=mat
        )
        top = _layer(modeler, design_geom, "top", h, "Top", expr)
        bottom = _layer(modeler, design_geom, "bottom", 0.0, "Bottom", expr)
        if top is None or bottom is None:
            raise _hfss_error(
                "design needs top and bottom copper for a lumped port", "GEOMETRY_FAILED"
            )
        primary = design.all_ports()[0]
        is_edge_wave = primary.kind == "wave" and primary.y_mm == 0.0
        port_sheet_height = primary.height_mm or (6 * sub.h_mm if primary.kind == "wave" else h)
        port_sheet_w = min(w, max(6 * pw, 10 * sub.h_mm)) if primary.kind == "wave" else pw
        if use_sym:
            ps_x0, ps_w = px, port_sheet_w / 2.0
        else:
            ps_x0, ps_w = px - port_sheet_w / 2.0, port_sheet_w
        port_sheet = modeler.create_rectangle(
            "XZ",
            [ps_x0, primary.y_mm, 0.0],
            [_mm_expr(port_sheet_height), ps_w],
            name="Port_Sheet",
        )
        margin = estimate_mesh(design, self.profile).air_margin_mm
        air = None
        if design.boundary.type == "pml":
            hfss.create_open_region(f"{design.spec.freq_ghz}GHz", "PML")
        else:
            air_x0 = px if use_sym else -margin
            air_w = (w - px + margin) if use_sym else (w + 2 * margin)
            air_y0 = 0.0 if is_edge_wave else -margin
            air_hb = (hb + margin) if is_edge_wave else (hb + 2 * margin)
            air = modeler.create_box(
                [air_x0, air_y0, -margin],
                [air_w, air_hb, _mm_expr(sub.h_mm + 2 * margin)],
                name="Airbox",
                material="air",
            )
            if design.boundary.type == "febi":
                hfss.assign_febi(air.name)
            else:
                rad_faces = list(air.faces)
                sym_face = None
                if use_sym:
                    sym_face = min(rad_faces, key=lambda f: f.center[0])
                    rad_faces = [f for f in rad_faces if f.id != sym_face.id]
                if is_edge_wave:
                    rad_faces = [f for f in rad_faces if abs(f.center[1] - air_y0) > 1e-4]
                hfss.assign_radiation_boundary_to_faces(rad_faces, name="Radiation")
                if sym_face is not None:
                    hfss.assign_symmetry(
                        [sym_face],
                        name="Symmetry",
                        is_perfect_e=design.boundary.symmetry == "perfect_e",
                    )
        for k, via in enumerate(design.vias):  # plated through-holes: solid copper cylinders
            origin = (
                [*point_expr(via.x_mm, via.y_mm, *expr), 0.0] if expr else [via.x_mm, via.y_mm, 0.0]
            )
            modeler.create_cylinder(
                orientation="Z",
                origin=origin,
                radius=via.drill_mm / 2,
                height=h,
                name=f"Via_{k}",
                material="copper",
            )
        hfss.assign_finite_conductivity(
            [top, bottom],
            material="copper",
            use_thickness=True,
            thickness=f"{sub.cu_t_mm}mm",
            name="Copper",
        )
        for el in design.lumped:
            sheet = _sheet(
                modeler,
                _polygons(from_models([el.polygon]))[0],
                h,
                f"Lumped_{el.name}",
                expr,
            )
            if el.kind == "impedance":
                hfss.assign_impedance_to_sheet(
                    sheet.name, name=f"Z_{el.name}", resistance=el.impedance_ohm_sq
                )
            else:
                hfss.assign_lumped_rlc_to_sheet(
                    sheet.name,
                    start_direction=hfss.axis_directions.YPos,
                    name=f"RLC_{el.name}",
                    rlc_type="Serial" if el.connection == "series" else "Parallel",
                    resistance=el.r_ohm or None,
                    inductance=(el.l_nh * 1e-9) if el.l_nh else None,
                    capacitance=(el.c_pf * 1e-12) if el.c_pf else None,
                )
        for port_def in design.all_ports():
            if port_def is primary:
                sheet = port_sheet
            else:
                sheet = modeler.create_rectangle(
                    "XZ",
                    [port_def.x_mm - port_def.width_mm / 2, port_def.y_mm, 0.0],
                    [port_def.height_mm or h, port_def.width_mm],
                    name=f"Port_Sheet_{port_def.name}",
                )
            z0 = port_def.impedance_ohm
            if use_sym and design.boundary.symmetry == "perfect_h":
                z0 *= 0.5
            port_kwargs: dict[str, Any] = {
                "assignment": sheet,
                "reference": bottom,
                "integration_line": [
                    [port_def.x_mm, port_def.y_mm, sub.h_mm],
                    [port_def.x_mm, port_def.y_mm, 0.0],
                ],
                "impedance": z0,
                "name": port_def.name,
            }
            if port_def.kind == "wave":
                port = hfss.wave_port(
                    assignment=sheet,
                    integration_line=port_kwargs["integration_line"],
                    impedance=z0,
                    name=port_def.name,
                )
            else:
                port = hfss.lumped_port(**port_kwargs)
            if not port:
                raise _hfss_error(f"failed to assign port {port_def.name}", "PORT_FAILED")
        f0 = design.spec.freq_ghz
        setup = hfss.create_setup(SETUP)
        # Adapt the mesh at the highest frequency of interest (standard broadband practice).
        f_adapt = max(f0, design.spec.band_ghz()[1])
        setup.props["Frequency"] = f"{f_adapt}GHz"
        for mesh_key, mesh_val in (FINE if fine else COARSE).items():
            setup.props[mesh_key] = mesh_val
        setup.props["MinimumConvergedPasses"] = 1
        setup.props["PercentRefinement"] = 20
        setup.update()
        f_lo, f_hi = sweep_range(design)
        sweep = hfss.create_linear_count_sweep(
            setup=SETUP,
            unit="GHz",
            start_frequency=round(f_lo, 6),
            stop_frequency=round(f_hi, 6),
            num_of_freq_points=SWEEP_POINTS,
            name=SWEEP,
            save_fields=False,
            save_rad_fields=False,
            sweep_type="Interpolating",
        )
        if not sweep:
            raise _hfss_error("failed to create the frequency sweep", "SETUP_FAILED")
        if farfield:
            hfss.insert_infinite_sphere(
                definition="Theta-Phi",
                phi_start=0,
                phi_stop=360,
                phi_step=10,
                theta_start=0,
                theta_stop=180,
                theta_step=5,
                name="Sphere",
            )
        return {"substrate": substrate, "top": top, "bottom": bottom, "air_margin_mm": margin}

    def validate(self, hfss: Any, run_dir: Path, *, ports: int = 1) -> None:
        log = run_dir / "validation_simple.log"
        simple_ok = True
        try:
            simple_ok = bool(hfss.validate_simple(log_file=str(log)))
        except Exception:
            simple_ok = True  # not fatal; the full validation below is authoritative
        messages, valid = hfss.validate_full_design(output_dir=str(run_dir), ports=ports)
        (run_dir / "validation.txt").write_text("\n".join(messages), encoding="utf-8")
        if not (valid and simple_ok):
            text = "\n".join(messages)
            if log.exists():
                text += "\n" + log.read_text(encoding="utf-8", errors="replace")
            raise _hfss_error(
                "HFSS design validation failed; see validation.txt",
                sess.classify(text, "VALIDATION_FAILED"),
                validation=text[-2000:],
            )

    def s11(self, hfss: Any, *, port_name: str = "P1") -> tuple[np.ndarray, np.ndarray]:
        exprs = [f"re(S({port_name},{port_name}))", f"im(S({port_name},{port_name}))"]
        data = hfss.post.get_solution_data(
            expressions=exprs, setup_sweep_name=f"{SETUP} : {SWEEP}", primary_sweep_variable="Freq"
        )
        if not data:
            raise _hfss_error("HFSS returned no S11 data", "NO_RESULTS")
        f, re_ = data.get_expression_data(expression=exprs[0], formula="real")
        _, im_ = data.get_expression_data(expression=exprs[1], formula="real")
        freq = np.asarray([float(x) for x in f], dtype=np.float64)
        s11 = np.asarray(re_, dtype=np.float64) + 1j * np.asarray(im_, dtype=np.float64)
        if freq.size == 0 or freq.size != s11.size:
            raise _hfss_error("HFSS returned an empty or inconsistent S11 sweep", "NO_RESULTS")
        if freq.max() > 1e3:  # Hz -> GHz if the API returned SI units
            freq = freq / 1e9
        order = np.argsort(freq)
        return freq[order], s11[order].astype(np.complex128)

    def s11_or_touchstone(
        self,
        hfss: Any,
        run_dir: Path,
        native: str | None,
        log: Callable[[str], None],
        *,
        port_name: str = "P1",
    ) -> tuple[np.ndarray, np.ndarray]:
        """S11 from the report API, else from HFSS's own Touchstone export.

        PyAEDT 1.9's report API evaluates every design variable through `GetObjType`, which
        AEDT 2024 R1 rejects over gRPC for some parametric designs. The Touchstone export
        does not go through that path.
        """
        try:
            return self.s11(hfss, port_name=port_name)
        except Exception as exc:
            if native is None:
                raise
            log(f"report API failed ({type(exc).__name__}: {exc}); reading S11 from {native}")
            freq, s11 = read_touchstone(run_dir / native)
            order = np.argsort(freq)
            return freq[order], s11[order]

    def export_native_touchstone(
        self, hfss: Any, run_dir: Path, log: Callable[[str], None], n_ports: int = 1
    ) -> str | None:
        """HFSS's own Touchstone export, verified non-empty (kept alongside our own file)."""
        out = run_dir / f"hfss_native.s{n_ports}p"
        try:
            hfss.export_touchstone(setup=SETUP, sweep=SWEEP, output_file=str(out))
        except Exception as exc:
            log(f"native touchstone export failed: {exc}")
            return None
        if not out.exists() or out.stat().st_size < 50:
            log("native touchstone export produced no data")
            return None
        return out.name

    @staticmethod
    def _farfield_from_csv(
        data: Any, run_dir: Path | None = None
    ) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray]] | None:
        """Read full (Phi, Theta) arrays via PyAEDT's CSV export when available."""
        if not hasattr(data, "export_data_to_csv"):
            return None
        import csv
        import tempfile

        tmp_dir = run_dir or Path(tempfile.gettempdir())
        tmp_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            prefix="_farfield_tmp_", suffix=".csv", dir=tmp_dir, delete=False
        ) as handle:
            csv_path = Path(handle.name)
        try:
            data.export_data_to_csv(str(csv_path))
            if not csv_path.exists():
                return None
            text = csv_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(text) < 2:
                return None
            delim = ";" if ";" in text[0] else ","
            rows = list(csv.DictReader(text, delimiter=delim))
            if not rows:
                return None
            phi_col = next((c for c in rows[0] if c.startswith("Phi")), None)
            theta_col = next((c for c in rows[0] if c.startswith("Theta")), None)
            if not phi_col or not theta_col:
                return None
            phis = sorted({float(r[phi_col]) for r in rows})
            thetas = sorted({float(r[theta_col]) for r in rows})
            phi_idx = {v: i for i, v in enumerate(phis)}
            theta_idx = {v: j for j, v in enumerate(thetas)}
            grids: dict[str, np.ndarray] = {}
            for expr in ("RealizedGainTotal", "GainTotal", "DirTotal"):
                col = next(
                    (c for c in rows[0] if c == expr or c.startswith(f"{expr} (Real)")),
                    None,
                )
                if col is None:
                    return None
                arr = np.full((len(phis), len(thetas)), np.nan, dtype=float)
                for r in rows:
                    arr[phi_idx[float(r[phi_col])], theta_idx[float(r[theta_col])]] = float(r[col])
                # Missing samples must not silently become fabricated zero-gain points.
                if not np.all(np.isfinite(arr)):
                    return None
                grids[expr] = arr
            return np.asarray(phis, dtype=float), np.asarray(thetas, dtype=float), grids
        finally:
            csv_path.unlink(missing_ok=True)

    @staticmethod
    def _farfield_grid(data: Any, expr: str, phi: np.ndarray, theta: np.ndarray) -> np.ndarray:
        """Extract a (phi, theta) array from PyAEDT SolutionData across PyAEDT versions."""
        sol_map = getattr(data, "_solutions_real", None)
        if isinstance(sol_map, dict) and expr in sol_map:
            arr = np.asarray(sol_map[expr], dtype=float).ravel()
            if arr.size == phi.size * theta.size:
                return arr.reshape(phi.size, theta.size)
        if hasattr(data, "data_real"):
            arr = np.asarray(data.data_real(expr), dtype=float).ravel()
            if arr.size == phi.size * theta.size:
                return arr.reshape(phi.size, theta.size)
        raise RuntimeError(f"cannot extract 3D far-field grid for {expr}")

    def farfield(
        self, hfss: Any, log: Callable[[str], None], run_dir: Path | None = None
    ) -> tuple[float | None, float | None, dict[str, Any] | None]:
        try:
            data = hfss.post.get_solution_data(
                expressions=["RealizedGainTotal", "GainTotal", "DirTotal"],
                setup_sweep_name=f"{SETUP} : LastAdaptive",
                report_category="Far Fields",
                context="Sphere",
                primary_sweep_variable="Theta",
                variations={"Theta": ["All"], "Phi": ["All"]},
            )
            if not data:
                raise RuntimeError("no far-field data")
            csv_res = self._farfield_from_csv(data, run_dir=run_dir)
            if csv_res is not None:
                phi, theta, grids = csv_res
                rg, gt, dirt = grids["RealizedGainTotal"], grids["GainTotal"], grids["DirTotal"]
            else:
                intrinsics = getattr(data, "intrinsics", None) or {}
                theta = np.asarray(intrinsics.get("Theta", np.arange(0, 181, 5)), dtype=float)
                phi = np.asarray(intrinsics.get("Phi", np.arange(0, 361, 10)), dtype=float)
                rg = self._farfield_grid(data, "RealizedGainTotal", phi, theta)
                dirt = self._farfield_grid(data, "DirTotal", phi, theta)
                gt = self._farfield_grid(data, "GainTotal", phi, theta)
            rg = np.asarray(rg, dtype=float)
            gt = np.asarray(gt, dtype=float)
            dirt = np.asarray(dirt, dtype=float)
            if rg.shape != gt.shape or gt.shape != dirt.shape or not rg.size:
                raise RuntimeError("far-field gain arrays are empty or have inconsistent shapes")
            finite_rg = rg[np.isfinite(rg) & (rg > 0)]
            if not finite_rg.size:
                raise RuntimeError("far-field realized gain has no positive finite samples")
            peak_rg = float(10 * np.log10(finite_rg.max()))
            # Gain and directivity must be compared at the same angular samples. Dividing
            # their independent maxima can bias efficiency when their peaks do not align.
            floor = dirt[np.isfinite(dirt) & (dirt > 0)].max(initial=0.0) * 1e-8
            valid = np.isfinite(gt) & np.isfinite(dirt) & (gt >= 0) & (dirt > floor)
            efficiency = None
            if np.any(valid):
                ratios = gt[valid] / dirt[valid]
                candidate_efficiency = float(np.median(ratios[np.isfinite(ratios)]))
                if 0 < candidate_efficiency <= 1.05:
                    efficiency = min(candidate_efficiency, 1.0)
            g = 10 * np.log10(np.maximum(rg, 1e-12))
            grid = {
                "theta_deg": theta.tolist(),
                "phi_deg": phi.tolist(),
                "gain_dbi": g.tolist(),
            }
            from ..analysis.pattern import pattern_summary

            summary = pattern_summary(theta, phi, dirt, gt, rg)
            summary["radiation_efficiency_median"] = efficiency
            cuts = {}
            for label, target_phi in (("phi=0", 0.0), ("phi=90", 90.0)):
                matches = np.where(np.isclose(phi, target_phi))[0]
                if matches.size:
                    idx = int(matches[0])
                    cuts[label] = {"theta_deg": theta.tolist(), "gain_dbi": grid["gain_dbi"][idx]}
            return (
                peak_rg,
                efficiency,
                {
                    "grid": grid,
                    "cuts": cuts,
                    "quantity": "RealizedGainTotal",
                    "efficiency_definition": "GainTotal/DirTotal (radiation efficiency)",
                    "summary": summary,
                },
            )
        except Exception as exc:  # far-field is optional; never fabricate values
            log(f"far-field extraction failed: {type(exc).__name__}: {exc}")
            return None, None, None

    def axial_ratio(self, hfss: Any, log: Callable[[str], None]) -> float | None:
        """Broadside (theta = 0) axial ratio in dB; None if HFSS cannot report it."""
        try:
            data = hfss.post.get_solution_data(
                expressions=["dB(AxialRatioValue)"],
                setup_sweep_name=f"{SETUP} : LastAdaptive",
                report_category="Far Fields",
                context="Sphere",
                primary_sweep_variable="Theta",
                variations={"Theta": ["0deg"], "Phi": ["0deg"]},
            )
            if not data:
                return None
            if hasattr(data, "get_expression_data"):
                _, raw = data.get_expression_data(expression="dB(AxialRatioValue)", formula="real")
                vals = [float(v) for v in raw]
            else:
                vals = [float(v) for v in data.data_real("dB(AxialRatioValue)")]
            return vals[0] if vals else None
        except Exception as exc:
            log(f"axial ratio unavailable: {type(exc).__name__}: {exc}")
            return None

    def stats(
        self, hfss: Any, run_dir: Path, log: Callable[[str], None]
    ) -> tuple[int | None, float | None]:
        mesh = delta = None
        try:
            p = run_dir / "mesh_stats.mstat"
            hfss.export_mesh_stats(SETUP, output_file=str(p))
            mesh = _parse_mesh_stats(p)
        except Exception as exc:
            log(f"mesh statistics unavailable: {exc}")
        try:
            p = run_dir / "convergence.conv"
            hfss.export_convergence(SETUP, output_file=str(p))
            delta = _parse_convergence(p)
        except Exception as exc:
            log(f"convergence data unavailable: {exc}")
        return mesh, delta

    def run(
        self,
        design: Design,
        run_dir: Path,
        *,
        farfield: bool,
        fine: bool,
        log: Callable[[str], None],
    ) -> SolveResult:
        est = estimate_mesh(design, self.profile)
        if not est.within_budget:
            raise _hfss_error(
                f"design exceeds the {self.profile.label} mesh budget",
                "STUDENT_MESH_LIMIT",
                **est.to_dict(),
            )
        removed = remove_run_locks(run_dir)
        if removed:
            log(f"removed stale locks in run dir: {removed}")
        safe_run = "".join(c if c.isalnum() or c == "_" else "_" for c in run_dir.name)
        project = run_dir / "hfss" / f"{DESIGN_NAME}_{safe_run}.aedt"
        project.parent.mkdir(parents=True, exist_ok=True)
        t_launch = time.perf_counter()
        hfss = self.open(project, run_dir)
        attached = bool(os.environ.get("ANTENNA_AEDT_PID"))
        t_open = time.perf_counter()
        try:
            log(
                f"building model ({'fine' if fine else 'coarse'} mesh, far-field={'on' if farfield else 'off'})"
            )
            self.build(hfss, design, fine=fine, farfield=farfield)
            self.validate(hfss, run_dir, ports=len(design.all_ports()))
            hfss.save_project(str(project), overwrite=True)
            t_build = time.perf_counter()
            plan = ram_plan(est.volume_elements, tasks=self.profile.tasks)
            est_ram = estimate_ram_gb(design, est, tasks=int(plan["tasks"]))
            log(
                f"solving on {self.profile.core_count} cores, {plan['tasks']} task(s) "
                f"(plan={plan['solver']}, est peak RAM ~{est_ram:.1f} GB)"
            )
            ok = hfss.analyze_setup(
                SETUP, cores=self.profile.core_count, tasks=int(plan["tasks"]), blocking=True
            )
            t_solve = time.perf_counter()
            messages = sess.native_messages(hfss)
            sess.write_json_atomic(run_dir / "messages.json", messages)
            if not ok:
                text = _error_text(hfss, messages)
                raise _hfss_error(
                    "HFSS solve failed; see messages.json",
                    sess.classify(text),
                    messages=text[-2000:],
                )
            native_errors = [*messages.get("error", []), *messages.get("fatal", [])]
            if native_errors:
                text = _error_text(hfss, messages)
                raise _hfss_error(
                    "HFSS reported solver errors after analysis; see messages.json",
                    sess.classify(text, "AEDT_ENGINE_TERMINATED"),
                    messages=text[-2000:],
                )
            hfss.save_project(str(project), overwrite=True)
            t_saved = time.perf_counter()
            n_ports = len(design.all_ports())
            native = self.export_native_touchstone(hfss, run_dir, log, n_ports)
            if self.parametric and native is not None:
                # Avoid PyAEDT 1.9 get_solution_data() access violation on AEDT 2024 R1 parametric designs.
                freq, s11 = read_touchstone(run_dir / native)
                order = np.argsort(freq)
                freq, s11 = freq[order], s11[order]
            else:
                freq, s11 = self.s11_or_touchstone(hfss, run_dir, native, log)
            s_matrix = None
            if n_ports > 1 and native:
                from ..analysis.nport import read_touchstone_n

                _, s_matrix = read_touchstone_n(run_dir / native, n_ports)
            t_s11 = time.perf_counter()
            mesh, delta = self.stats(hfss, run_dir, log)
            t_stats = time.perf_counter()
            if mesh is not None and mesh > self.profile.max_volume_elements:
                log(f"warning: reported mesh {mesh} exceeds the profile cap")
            gain = eff = ff = ar = None
            if farfield:
                gain, eff, ff = self.farfield(hfss, log, run_dir=run_dir)
                ar = self.axial_ratio(hfss, log)
                if ff is not None:
                    (run_dir / "farfield.json").write_text(
                        json.dumps(ff, indent=2, default=str), encoding="utf-8"
                    )
            notes = [f"native touchstone: {native}"] if native else []
            summary = (ff or {}).get("summary", {})
            log(f"solved: {freq.size} points, mesh={mesh}, deltaS={delta}")
            log(
                f"timing: launch {t_open - t_launch:.1f}s, build {t_build - t_open:.1f}s, solve {t_solve - t_build:.1f}s, save {t_saved - t_solve:.1f}s, "
                f"S11/touchstone {t_s11 - t_saved:.1f}s, mesh/convergence {t_stats - t_s11:.1f}s"
            )
            return SolveResult(
                freq_ghz=freq,
                s11=s11,
                mesh_elements=mesh,
                delta_s=delta,
                gain_dbi=gain,
                efficiency=eff,
                axial_ratio_db=ar,
                n_ports=n_ports,
                s_matrix=s_matrix,
                directivity_dbi=summary.get("directivity_dbi"),
                realized_gain_dbi=summary.get("realized_gain_dbi"),
                total_efficiency=summary.get("total_efficiency"),
                front_to_back_db=summary.get("front_to_back_db"),
                hpbw_e_deg=summary.get("hpbw_e_deg"),
                hpbw_h_deg=summary.get("hpbw_h_deg"),
                farfield=ff,
                notes=notes,
            )
        finally:
            try:
                if attached:
                    try:
                        hfss.close_project(save=False)
                    except Exception as exc:
                        log(
                            f"could not close attached project cleanly: {type(exc).__name__}: {exc}"
                        )
                # A tune session sets ANTENNA_KEEP_DESKTOP so the next solve can attach to this
                # desktop instead of paying the ~20 s launch cost again. The tune loop stops it.
                keep_desktop = not attached and sess.env_flag("ANTENNA_KEEP_DESKTOP")
                hfss.release_desktop(
                    close_projects=not attached,
                    close_desktop=not attached and not keep_desktop,
                )
            except Exception as exc:  # pragma: no cover - best effort
                log(f"release_desktop failed: {exc}")


def result_to_json(res: SolveResult) -> dict[str, Any]:
    return {
        "freq_ghz": res.freq_ghz.tolist(),
        "s11_re": res.s11.real.tolist(),
        "s11_im": res.s11.imag.tolist(),
        "mesh_elements": res.mesh_elements,
        "delta_s": res.delta_s,
        "gain_dbi": res.gain_dbi,
        "efficiency": res.efficiency,
        "axial_ratio_db": res.axial_ratio_db,
        "directivity_dbi": res.directivity_dbi,
        "realized_gain_dbi": res.realized_gain_dbi,
        "total_efficiency": res.total_efficiency,
        "front_to_back_db": res.front_to_back_db,
        "hpbw_e_deg": res.hpbw_e_deg,
        "hpbw_h_deg": res.hpbw_h_deg,
        "n_ports": res.n_ports,
        "s_matrix_re": None if res.s_matrix is None else res.s_matrix.real.tolist(),
        "s_matrix_im": None if res.s_matrix is None else res.s_matrix.imag.tolist(),
        "farfield": res.farfield,
        "notes": res.notes,
    }


def result_from_json(d: dict[str, Any]) -> SolveResult:
    return SolveResult(
        freq_ghz=np.asarray(d["freq_ghz"], dtype=np.float64),
        s11=(
            np.asarray(d["s11_re"], dtype=np.float64)
            + 1j * np.asarray(d["s11_im"], dtype=np.float64)
        ).astype(np.complex128),
        mesh_elements=d.get("mesh_elements"),
        delta_s=d.get("delta_s"),
        gain_dbi=d.get("gain_dbi"),
        efficiency=d.get("efficiency"),
        axial_ratio_db=d.get("axial_ratio_db"),
        directivity_dbi=d.get("directivity_dbi"),
        realized_gain_dbi=d.get("realized_gain_dbi"),
        total_efficiency=d.get("total_efficiency"),
        front_to_back_db=d.get("front_to_back_db"),
        hpbw_e_deg=d.get("hpbw_e_deg"),
        hpbw_h_deg=d.get("hpbw_h_deg"),
        n_ports=int(d.get("n_ports", 1)),
        s_matrix=(
            np.asarray(d["s_matrix_re"]) + 1j * np.asarray(d["s_matrix_im"])
            if d.get("s_matrix_re") is not None
            else None
        ),
        farfield=d.get("farfield"),
        notes=list(d.get("notes") or []),
    )


CACHE_VERSION = 3  # bumped: RAM plan, tasks, and solver mode affect solved output
CACHE_DIR_NAME = ".solve_cache"


def ram_plan(estimated_tets: int, *, ram_limit_gb: float = 12.0, tasks: int = 1) -> dict[str, Any]:
    """Choose a RAM-safe solver configuration for <=16 GB Windows workstations."""
    safe_tasks = 1 if estimated_tets >= 60_000 else max(1, int(tasks))
    solver = "iterative" if estimated_tets >= 120_000 else "direct"
    max_passes = 8 if estimated_tets >= 120_000 else 10
    max_delta_s = 0.03 if estimated_tets >= 80_000 else 0.02
    return {
        "ram_limit_gb": float(ram_limit_gb),
        "tasks": safe_tasks,
        "solver": solver,
        "max_passes": max_passes,
        "max_delta_s": max_delta_s,
    }


def cache_key(
    design: Design,
    profile: SolverProfile,
    *,
    fine: bool,
    farfield: bool,
    solver_plan: dict[str, Any] | None = None,
) -> str:
    """Stable hash of everything that changes the solved answer."""
    blob = json.dumps(
        {
            "v": CACHE_VERSION,
            "design": json.loads(design.model_dump_json()),
            "profile": [
                profile.name,
                profile.version,
                profile.student_version,
                profile.core_count,
                profile.tasks,
            ],
            "fine": fine,
            "farfield": farfield,
            "sweep_points": SWEEP_POINTS,
            "mesh": FINE if fine else COARSE,
            "solver_plan": solver_plan or {},
        },
        sort_keys=True,
        default=str,
    ).encode()
    return hashlib.sha256(blob).hexdigest()[:24]


def _cache_root(run_dir: Path) -> Path:
    """The store's run folders share one cache; a standalone run folder keeps its own.

    Sharing only under a `runs/` parent keeps the cache away from unrelated temp folders.
    """
    if run_dir.parent.name == "runs":
        return run_dir.parent / CACHE_DIR_NAME
    return run_dir / CACHE_DIR_NAME


def read_cached(run_dir: Path, key: str, log: Callable[[str], None]) -> SolveResult | None:
    path = _cache_root(run_dir) / f"{key}.json"
    if not path.is_file():
        return None
    try:
        res = result_from_json(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError):
        return None
    res.notes = [*res.notes, f"cached solve {key} ({path.parent})"]
    log(f"reused cached solve {key} from {path.parent} (no HFSS run)")
    return res


def write_cached(run_dir: Path, key: str, res: SolveResult) -> None:
    path = _cache_root(run_dir) / f"{key}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result_to_json(res)), encoding="utf-8")
    except OSError:
        pass  # a cache write failure must never fail a good solve


# =============================================================================================
# Worker-side supervisor
# =============================================================================================
class HfssEngine(Engine):
    name = "hfss"
    simulated = True

    def __init__(
        self,
        profile: SolverProfile | None = None,
        *,
        isolate: bool | None = None,
        timeout_s: float | None = None,
    ) -> None:
        self.profile = profile or resolve_profile()
        self.isolate = (not sess.env_flag("ANTENNA_HFSS_INPROCESS")) if isolate is None else isolate
        self.timeout_s = timeout_s or float(
            os.environ.get("ANTENNA_HFSS_TIMEOUT_S", DEFAULT_TIMEOUT_S)
        )

    def runner_command(self, run_dir: Path, *, farfield: bool, fine: bool) -> list[str]:
        cmd = [*python_cmd("antenna_cli.engine.hfss_runner"), str(run_dir)]
        if farfield:
            cmd.append("--farfield")
        if fine:
            cmd.append("--fine")
        return cmd

    def solve(
        self,
        design: Design,
        run_dir: Path,
        *,
        farfield: bool,
        fine: bool = False,
        cancel: Callable[[], bool],
        log: Callable[[str], None],
    ) -> SolveResult:
        solver_flags(self.profile)
        est = estimate_mesh(design, self.profile)
        if not est.within_budget:
            raise _hfss_error(
                f"design exceeds the {self.profile.label} mesh budget",
                "STUDENT_MESH_LIMIT",
                **est.to_dict(),
            )
        self.check_cancel(cancel)
        key = None
        if not sess.env_flag("ANTENNA_NO_CACHE"):
            key = cache_key(design, self.profile, fine=fine, farfield=farfield)
            hit = read_cached(run_dir, key, log)
            if hit is not None:
                return hit
        if not self.isolate:
            res = HfssSolver(self.profile).run(
                design, run_dir, farfield=farfield, fine=fine, log=log
            )
        else:
            res = self._supervise(
                design, run_dir, farfield=farfield, fine=fine, cancel=cancel, log=log
            )
        if key is not None:
            write_cached(run_dir, key, res)
        return res

    def _supervise(
        self,
        design: Design,
        run_dir: Path,
        *,
        farfield: bool,
        fine: bool,
        cancel: Callable[[], bool],
        log: Callable[[str], None],
    ) -> SolveResult:
        for name in (RESULT_FILE, ERROR_FILE, sess.SESSION_FILE):
            (run_dir / name).unlink(missing_ok=True)
        if not (run_dir / "design.json").exists():
            (run_dir / "design.json").write_text(design.model_dump_json(indent=2), encoding="utf-8")
        runner_log = run_dir / RUNNER_LOG
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0  # type: ignore[attr-defined,unused-ignore]
        with runner_log.open("ab") as fh:
            proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
                self.runner_command(run_dir, farfield=farfield, fine=fine),
                stdout=fh,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=flags,
                cwd=str(run_dir),  # AEDT writes batch.log to its working directory
                env=self._runner_env(),
            )
        log(f"hfss runner started (pid {proc.pid}, timeout {self.timeout_s:.0f} s)")
        deadline = time.time() + self.timeout_s
        offset = 0
        try:
            while proc.poll() is None:
                offset = self._forward_log(runner_log, offset, log)
                if cancel():
                    log("cancel requested: stopping the runner and its AEDT session")
                    self._stop(proc, run_dir, log)
                    raise Cancelled
                if time.time() > deadline:
                    self._stop(proc, run_dir, log)
                    raise _hfss_error(
                        f"HFSS solve exceeded the {self.timeout_s:.0f} s limit and was stopped",
                        "SOLVE_TIMEOUT",
                    )
                time.sleep(POLL_S)
        finally:
            self._forward_log(runner_log, offset, log)
        return self._collect(proc.returncode, run_dir, runner_log)

    @staticmethod
    def _runner_env() -> dict[str, str]:
        """Child environment: the parent's, with the package importable from any cwd."""
        env = dict(os.environ)
        pkg_root = str(Path(__file__).resolve().parents[2])  # .../src
        parts = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
        resolved = [str(Path(p).resolve()) for p in parts]
        if pkg_root not in resolved:
            parts.insert(0, pkg_root)
        env["PYTHONPATH"] = os.pathsep.join(str(Path(p).resolve()) for p in parts)
        return env

    @staticmethod
    def _forward_log(path: Path, offset: int, log: Callable[[str], None]) -> int:
        try:
            with path.open("rb") as fh:
                fh.seek(offset)
                chunk = fh.read()
        except OSError:
            return offset
        for line in chunk.decode("utf-8", errors="replace").splitlines():
            if line.strip():
                log(f"[runner] {line.rstrip()}")
        return offset + len(chunk)

    @staticmethod
    def _stop(proc: subprocess.Popen[bytes], run_dir: Path, log: Callable[[str], None]) -> None:
        stopped = sess.stop_owned_session(run_dir)
        if proc.poll() is None:
            sess.kill_tree(proc.pid)
        log(f"stopped: {stopped['stopped'] or 'runner only'}")

    @staticmethod
    def _collect(returncode: int | None, run_dir: Path, runner_log: Path) -> SolveResult:
        result = run_dir / RESULT_FILE
        if result.exists():
            return result_from_json(json.loads(result.read_text(encoding="utf-8")))
        err = run_dir / ERROR_FILE
        if err.exists():
            e = json.loads(err.read_text(encoding="utf-8"))
            raise AntennaError(
                e["message"],
                code=ExitCode(e.get("exit_code", 4)),
                subcode=e.get("subcode", "HFSS_ERROR"),
                details=e.get("details") or {},
            )
        tail = (
            runner_log.read_text(encoding="utf-8", errors="replace")[-2000:]
            if runner_log.exists()
            else ""
        )
        stopped = sess.stop_owned_session(run_dir)  # a crashed runner may leave its AEDT behind
        raise _hfss_error(
            f"HFSS runner exited with code {returncode} without a result",
            sess.classify(tail, "RUNNER_CRASHED"),
            log_tail=tail,
            cleanup=stopped,
        )
