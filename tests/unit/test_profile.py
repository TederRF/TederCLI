"""Full-AEDT discovery: ANSYSEM_ROOT<vvv> variables, ANTENNA_AEDT_VERSION, the 2024 R1 floor."""

from __future__ import annotations

import sys

import pytest

from antenna_cli import profile as prof
from antenna_cli.errors import AntennaError

EXE = "ansysedt.exe" if sys.platform == "win32" else "ansysedt"


def _install(tmp_path, tag: str):
    root = tmp_path / tag
    root.mkdir()
    (root / EXE).write_text("")
    return root


@pytest.mark.parametrize(
    ("text", "expected"),
    [("2025.2", (2025, 2)), ("25.2", (2025, 2)), ("252", (2025, 2)), ("2024R1", (2024, 1))],
)
def test_parse_aedt_version(text, expected):
    assert prof.parse_aedt_version(text) == expected


def test_parse_aedt_version_rejects_garbage():
    with pytest.raises(AntennaError):
        prof.parse_aedt_version("latest")


def test_full_installs_filters_old_and_student(tmp_path):
    env = {
        "ANSYSEM_ROOT232": str(tmp_path / "v232"),  # below the 2024 R1 floor
        "ANSYSEM_ROOT241": str(tmp_path / "v241"),
        "ANSYSEM_ROOT252": str(tmp_path / "v252"),
        "ANSYSEMSV_ROOT252": str(tmp_path / "student"),  # Student: not a full install
    }
    assert list(prof.full_installs(env)) == ["2024.1", "2025.2"]


def test_newest_installed_full_version_wins(tmp_path):
    env = {
        "ANSYSEM_ROOT241": str(_install(tmp_path, "v241")),
        "ANSYSEM_ROOT261": str(_install(tmp_path, "v261")),
        "ANSYSEM_ROOT262": str(tmp_path / "missing"),  # variable left behind, no exe
    }
    p = prof.full_ansys_profile(env)
    assert (p.version, p.student_version, p.name) == ("2026.1", False, "ansys")
    assert p.executable.endswith(EXE) and "v261" in p.executable


def test_env_override_selects_version(tmp_path):
    env = {
        "ANSYSEM_ROOT241": str(_install(tmp_path, "v241")),
        "ANSYSEM_ROOT252": str(_install(tmp_path, "v252")),
        prof.ENV_AEDT_VERSION: "2024.1",
    }
    p = prof.full_ansys_profile(env)
    assert p.version == "2024.1" and "v241" in p.executable


def test_env_override_below_floor_is_refused():
    with pytest.raises(AntennaError) as exc:
        prof.full_ansys_profile({prof.ENV_AEDT_VERSION: "2023.2"})
    assert exc.value.subcode == "AEDT_TOO_OLD"


def test_no_full_install_falls_back_to_2024r1_default():
    assert prof.full_ansys_profile({}) is prof.ANS_YS


def test_statuses_list_student_and_each_full_install(tmp_path, monkeypatch):
    for key in [k for k in list(prof.os.environ) if k.upper().startswith("ANSYSEM_ROOT")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("ANSYSEM_ROOT241", str(_install(tmp_path, "v241")))
    monkeypatch.setenv("ANSYSEM_ROOT252", str(_install(tmp_path, "v252")))
    rows = prof.profile_statuses()
    assert [(r["name"], r["version"]) for r in rows] == [
        ("student", "2025.2"),
        ("ansys", "2024.1"),
        ("ansys", "2025.2"),
    ]
    assert all(r["installed"] for r in rows[1:])
