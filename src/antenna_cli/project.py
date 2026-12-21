"""`antenna.yaml` project file: the reproducible, source-controllable input to `antenna run`.

The file is validated with pydantic and parsed with `yaml.safe_load`; it is never evaluated.
Precedence, low to high: defaults < project file < command flags < environment.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from .errors import invalid
from .schemas import Spec

PROJECT_FILE = "antenna.yaml"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Selection(_Strict):
    type: str = "auto"
    family: str = "auto"
    allow_unvalidated: bool = False


class SolverConfig(_Strict):
    engine: Literal["hfss", "fake"] = "hfss"
    profile: str = "auto"
    adaptive: bool = True
    farfield: bool = False
    max_parallel_jobs: int = Field(default=1, ge=1, le=1)
    timeout_s: float = Field(default=3600.0, gt=0)


class OptimizationConfig(_Strict):
    enabled: bool = True
    backend: str = "auto"
    max_evaluations: int = Field(default=25, ge=1)
    wall_time_s: float = Field(default=3600.0, gt=0)
    objectives: list[str] = Field(default_factory=lambda: ["s11_over_band"])


class ConvergenceConfig(_Strict):
    max_delta_s: float = Field(default=0.01, gt=0)
    min_consecutive_passes: int = Field(default=2, ge=1)


class ToleranceConfig(_Strict):
    enabled: bool = False
    samples: int = Field(default=40, ge=1)


class ValidationConfig(_Strict):
    convergence: ConvergenceConfig = Field(default_factory=ConvergenceConfig)
    tolerance: ToleranceConfig = Field(default_factory=ToleranceConfig)
    require_gain_efficiency_checks: bool = True


class FabricationConfig(_Strict):
    profile: str = "standard"
    export_on_pass: bool = False


class ArtifactsConfig(_Strict):
    directory: str = "runs"


class ProjectFile(_Strict):
    schema_version: str = "2"
    project: str = "antenna"
    spec: Spec
    selection: Selection = Field(default_factory=Selection)
    solver: SolverConfig = Field(default_factory=SolverConfig)
    optimization: OptimizationConfig = Field(default_factory=OptimizationConfig)
    validation: ValidationConfig = Field(default_factory=ValidationConfig)
    fabrication: FabricationConfig = Field(default_factory=FabricationConfig)
    artifacts: ArtifactsConfig = Field(default_factory=ArtifactsConfig)


def load_project(path: Path) -> ProjectFile:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise invalid(f"project file not found: {path}", "PROJECT_NOT_FOUND") from None
    except yaml.YAMLError as exc:
        raise invalid(f"invalid YAML in {path.name}: {exc}", "BAD_PROJECT") from exc
    if not isinstance(data, dict):
        raise invalid("project file must be a YAML mapping", "BAD_PROJECT")
    try:
        return ProjectFile.model_validate(data)
    except ValueError as exc:
        raise invalid(f"invalid project file: {exc}", "BAD_PROJECT") from exc


def save_project(project: ProjectFile, path: Path) -> None:
    path.write_text(
        yaml.safe_dump(project.model_dump(mode="json"), sort_keys=False), encoding="utf-8"
    )


def project_from_spec(
    spec: Spec, *, name: str, family: str = "auto", substrate: str | None = None
) -> ProjectFile:
    data = spec.model_dump(mode="json")
    if substrate:
        data["substrate"] = substrate
    return ProjectFile(
        project=name,
        spec=Spec.model_validate(data),
        selection=Selection(type=spec.type, family=family),
    )


def effective_spec(project: ProjectFile) -> Spec:
    """Spec plus the selected type; command-line overrides are applied by the caller."""
    if project.selection.type == "auto":
        return project.spec
    return project.spec.model_copy(update={"type": project.selection.type})


def artifacts_dir(project_path: Path, project: ProjectFile) -> Path:
    root = project_path.resolve().parent
    out = (root / project.artifacts.directory).resolve()
    if not out.is_relative_to(root):
        raise invalid(
            f"artifacts directory escapes the project: {project.artifacts.directory}",
            "PATH_ESCAPE",
        )
    return out


def effective_config(project_path: Path) -> dict[str, Any]:
    return load_project(project_path).model_dump(mode="json")
