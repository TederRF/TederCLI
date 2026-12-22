"""Engine interface. Engines solve a design and return raw S11 (and optional far-field)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..schemas import Design


class Cancelled(Exception):
    """Raised by an engine when the job's cancel flag was set."""


@dataclass
class SolveResult:
    freq_ghz: NDArray[np.float64]
    s11: NDArray[np.complex128]
    mesh_elements: int | None = None
    delta_s: float | None = None
    gain_dbi: float | None = None
    efficiency: float | None = None
    axial_ratio_db: float | None = None
    directivity_dbi: float | None = None
    realized_gain_dbi: float | None = None
    total_efficiency: float | None = None
    front_to_back_db: float | None = None
    hpbw_e_deg: float | None = None
    hpbw_h_deg: float | None = None
    n_ports: int = 1
    s_matrix: Any | None = None
    sar: dict[str, Any] | None = None
    farfield: dict[str, Any] | None = None
    notes: list[str] = field(default_factory=list)


class Engine(ABC):
    name: str
    simulated: bool  # True only when a real electromagnetic solver produced the data

    @abstractmethod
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
        """Solve `design`. Must check `cancel()` between phases and raise `Cancelled`."""

    def check_cancel(self, cancel: Callable[[], bool]) -> None:
        if cancel():
            raise Cancelled
