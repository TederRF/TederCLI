import subprocess
from pathlib import Path

from antenna_cli import doctor

REPO = Path(__file__).resolve().parents[2]
FORBIDDEN = {".pdf", ".xlsx", ".xls", ".docx", ".pptx", ".aedt", ".aedtz", ".lock", ".log"}
SKIP = {
    ".git",
    ".deps",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".antenna",
    "runs",
    "site",
    "build",
    "dist",
}


def _files():
    for p in REPO.rglob("*"):
        if p.is_file() and not (set(p.relative_to(REPO).parts) & SKIP):
            yield p


def test_no_proprietary_or_solver_files_in_the_repo():
    bad = [str(p.relative_to(REPO)) for p in _files() if p.suffix.lower() in FORBIDDEN]
    assert bad == []


def test_gitignore_blocks_the_forbidden_types():
    text = (REPO / ".gitignore").read_text()
    for pattern in (
        "*.pdf",
        "*.xlsx",
        "*.docx",
        "*.aedt",
        "*.aedtresults/",
        "*.lock",
        ".pyaedt_lib/",
        ".deps/",
    ):
        assert pattern in text


def test_community_files_exist():
    for name in (
        "LICENSE",
        "README.md",
        "CONTRIBUTING.md",
        "CODE_OF_CONDUCT.md",
        "SECURITY.md",
        "GOVERNANCE.md",
        "CHANGELOG.md",
        "CITATION.cff",
        "THIRD_PARTY_NOTICES.md",
    ):
        assert (REPO / name).is_file(), name
    assert "Apache License" in (REPO / "LICENSE").read_text()


def test_doctor_schema():
    r = doctor.run_doctor()
    assert set(r) == {"ok", "version", "checks", "hfss"}
    assert all({"name", "status", "detail"} <= set(c) for c in r["checks"])
    active = doctor.resolve_profile()
    assert r["hfss"]["profile"] == active.name
    assert r["hfss"]["limits"]["max_volume_elements"] == active.max_volume_elements
    assert r["hfss"]["limits"]["flags"]["student_version"] is active.student_version
    assert {p["name"] for p in r["hfss"]["profiles"]} == {"student", "ansys"}


def test_doctor_never_starts_or_stops_processes(monkeypatch):
    seen = []
    real = subprocess.run

    def spy(cmd, *a, **kw):
        seen.append(cmd)
        return real(cmd, *a, **kw)

    monkeypatch.setattr(subprocess, "run", spy)
    doctor.run_doctor()
    assert all(c[0] == "tasklist" for c in seen)


def test_lock_scan_is_bounded(tmp_path):
    deep = tmp_path
    for i in range(8):
        deep = deep / f"d{i}"
    deep.mkdir(parents=True)
    (deep / "x.lock").write_text("")
    (tmp_path / "top.lock").write_text("")
    found = doctor.lock_files(tmp_path)
    assert any(f.endswith("top.lock") for f in found)
    assert not any(f.endswith("x.lock") for f in found)  # beyond the depth cap
