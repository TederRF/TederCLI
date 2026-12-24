import os
import subprocess
from pathlib import Path

from antenna_cli import doctor

REPO = Path(__file__).resolve().parents[2]
FORBIDDEN = {".pdf", ".xlsx", ".xls", ".docx", ".pptx", ".aedt", ".aedtz", ".lock", ".log"}


def _files(repo: Path = REPO):
    # Only inspect files Git would include in a commit. Ansys writes ignored
    # batch.log files into the current directory during real solver runs.
    tracked_or_unignored = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=repo,
        check=True,
        capture_output=True,
    ).stdout.split(b"\0")
    for name in tracked_or_unignored:
        p = repo / os.fsdecode(name)
        if p.is_file():
            yield p


def test_no_proprietary_or_solver_files_in_the_repo():
    bad = [str(p.relative_to(REPO)) for p in _files() if p.suffix.lower() in FORBIDDEN]
    assert bad == []


def test_hygiene_checks_tracked_files_and_skips_ignored_dependencies(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    (tmp_path / ".gitignore").write_text(".venv/\n*.pdf\n", encoding="utf-8")
    env = tmp_path / ".venv"
    env.mkdir()
    (env / "dependency.pdf").write_text("installed dependency", encoding="utf-8")
    forbidden = tmp_path / "étude RF.pdf"
    forbidden.write_text("tracked document", encoding="utf-8")
    git("add", "-f", forbidden.name)
    assert {p.name for p in _files(tmp_path) if p.suffix in FORBIDDEN} == {forbidden.name}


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
