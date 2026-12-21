"""N-parameter optimization behind one interface (Nelder-Mead built in, Optuna optional)."""

from __future__ import annotations

from .base import NelderMeadOptimizer, Optimizer, OptimizerResult, OptunaOptimizer
from .engine import optimize_design

__all__ = [
    "NelderMeadOptimizer",
    "Optimizer",
    "OptimizerResult",
    "OptunaOptimizer",
    "optimize_design",
]
