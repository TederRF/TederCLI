"""Real HFSS S11 curves recorded from Ansys EDT 2024 R1 runs (see tests/data/hfss/index.json)."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np

from antenna_cli.analysis.metrics import read_touchstone

DATA = Path(__file__).resolve().parent / "data" / "hfss"


@cache
def index() -> dict[str, dict[str, Any]]:
    files: dict[str, dict[str, Any]] = json.loads((DATA / "index.json").read_text("utf-8-sig"))[
        "files"
    ]
    return files


def curve(name: str) -> tuple[np.ndarray, np.ndarray]:
    """(freq_ghz, complex S11) of a recorded HFSS solve."""
    return read_touchstone(DATA / f"{name}.s1p")


def meta(name: str) -> dict[str, Any]:
    return index()[name]
