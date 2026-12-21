"""Run manifest: what was requested, which engine produced it, and artifact hashes.

`manifest.input.json` is written before the first solve (request, design and profile).
`manifest.json` is the final record with mesh, timing, validation status and a SHA-256 for
every artifact. `verify_manifest` recomputes those hashes so tampering is visible.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import shutil
import subprocess
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import __version__
from .profile import SolverProfile
from .schemas import ArtifactHash, Design, RunManifest, ValidationReport

ARTIFACT_NAMES = (
    "design.json",
    "options.json",
    "s11.csv",
    "results.s1p",
    "hfss_native.s1p",
    "metrics.json",
    "verdict.json",
    "validation.json",
    "messages.json",
    "validation.txt",
    "mesh_stats.mstat",
    "convergence.conv",
    "farfield.json",
    "aedt_session.json",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def hash_json(data: Any) -> str:
    blob = json.dumps(data, sort_keys=True, default=str).encode()
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def _git_commit() -> str | None:
    git = shutil.which("git")
    if git is None:
        return None
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [git, "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None if out.returncode == 0 else None


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def engine_record(profile: SolverProfile, engine: str) -> dict[str, Any]:
    return {
        "name": engine,
        "aedt_version": profile.version if engine == "hfss" else None,
        "pyaedt_version": _package_version("pyaedt") if engine == "hfss" else None,
        "profile": profile.name,
        "cores": profile.core_count,
        "flags": {
            "version": profile.version,
            "student_version": profile.student_version,
            "remove_lock": profile.remove_lock,
            "grpc_secure_mode": profile.grpc_secure_mode,
        },
    }


def artifact_hashes(run_dir: Path, names: Iterable[str] = ARTIFACT_NAMES) -> list[ArtifactHash]:
    out: list[ArtifactHash] = []
    for name in names:
        path = run_dir / name
        if path.is_file():
            out.append(ArtifactHash(path=name, sha256=sha256_file(path), bytes=path.stat().st_size))
    return out


def _base_manifest(
    *,
    run_id: str,
    design: Design,
    request: dict[str, Any],
    profile: SolverProfile,
    engine: str,
    status: str,
) -> RunManifest:
    return RunManifest(
        run_id=run_id,
        tool={"name": "antenna-cli", "version": __version__, "git_commit": _git_commit()},
        created_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        request=request,
        spec_hash=hash_json(design.spec.model_dump(mode="json")),
        design_hash=hash_json(design.model_dump(mode="json")),
        family=design.family,
        engine=engine_record(profile, engine),
        materials=[
            {
                "id": design.substrate.id,
                "er": design.substrate.er,
                "tand": design.substrate.tand,
                "h_mm": design.substrate.h_mm,
                "source": design.substrate.source,
            }
        ],
        status=status,
    )


def write_input_manifest(
    run_dir: Path,
    *,
    run_id: str,
    design: Design,
    request: dict[str, Any],
    profile: SolverProfile,
    engine: str,
) -> RunManifest:
    """Write the pre-solve record, so a crashed solve still has provenance."""
    manifest = _base_manifest(
        run_id=run_id,
        design=design,
        request=request,
        profile=profile,
        engine=engine,
        status="running",
    )
    (run_dir / "manifest.input.json").write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )
    return manifest


def write_manifest(
    run_dir: Path,
    *,
    run_id: str,
    design: Design,
    request: dict[str, Any],
    profile: SolverProfile,
    engine: str,
    mesh: dict[str, Any],
    timing: dict[str, float],
    validation: ValidationReport | None,
) -> RunManifest:
    manifest = _base_manifest(
        run_id=run_id, design=design, request=request, profile=profile, engine=engine, status="done"
    )
    manifest.mesh = mesh
    manifest.timing = timing
    manifest.validation = (
        {"report": "validation.json", "status": validation.overall} if validation else {}
    )
    manifest.artifacts = artifact_hashes(run_dir)
    (run_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return manifest


def read_manifest(run_dir: Path) -> RunManifest | None:
    path = run_dir / "manifest.json"
    if not path.is_file():
        return None
    try:
        return RunManifest.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def verify_manifest(run_dir: Path) -> dict[str, Any]:
    """Recompute artifact hashes; `ok` is false if a file changed or went missing."""
    manifest = read_manifest(run_dir)
    if manifest is None:
        return {"ok": False, "error": "manifest.json not found", "mismatches": []}
    mismatches = []
    for art in manifest.artifacts:
        path = run_dir / art.path
        if not path.is_file():
            mismatches.append({"path": art.path, "problem": "missing"})
            continue
        actual = sha256_file(path)
        if actual != art.sha256:
            mismatches.append(
                {"path": art.path, "problem": "hash", "expected": art.sha256, "actual": actual}
            )
    return {"ok": not mismatches, "run_id": manifest.run_id, "mismatches": mismatches}
