"""How antenna-cli re-launches itself and its HFSS child process.

A source install runs ``python -m antenna_cli``. A frozen build (PyInstaller or similar) has no
usable ``-m`` interpreter, and the HFSS child needs PyAEDT, which is installed separately and
licensed by the user. ``ANTENNA_PYTHON`` names the Python that has PyAEDT; it always wins.
"""

from __future__ import annotations

import os
import sys

from .errors import AntennaError, ExitCode

ENV_PYTHON = "ANTENNA_PYTHON"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def runtime_python() -> list[str] | None:
    """The Python that can run the HFSS child, or None when a frozen build has none."""
    override = os.environ.get(ENV_PYTHON)
    if override:
        return [override]
    if is_frozen():
        return None
    return [sys.executable]


def python_cmd(module: str) -> list[str]:
    """Command prefix that runs ``module`` with a Python that can import PyAEDT."""
    py = runtime_python()
    if py is None:
        raise AntennaError(
            f"this build has no bundled Python for {module}; set {ENV_PYTHON} to a Python 3.12 "
            "that has `pip install antenna-cli[hfss]`",
            code=ExitCode.SOLVER_ERROR,
            subcode="PYTHON_RUNTIME_MISSING",
            details={"env": ENV_PYTHON},
        )
    return [*py, "-m", module]


def cli_cmd() -> list[str]:
    """Command prefix that re-invokes this same ``antenna`` CLI."""
    if is_frozen():
        return [sys.executable]
    return [sys.executable, "-m", "antenna_cli"]
