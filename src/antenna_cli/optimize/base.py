"""Optimizer interface and two backends.

`Optimizer.optimize` minimizes a scalar objective over a bounded parameter dict. The
built-in Nelder-Mead backend has no dependencies; Optuna is used when installed.
"""

from __future__ import annotations

import contextlib
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast

from ..errors import AntennaError, ExitCode

Evaluate = Callable[[dict[str, float]], float]
Progress = Callable[[dict[str, float], float], None]


@dataclass
class OptimizerResult:
    best_params: dict[str, float]
    best_score: float
    evaluations: int
    history: list[dict[str, object]] = field(default_factory=list)


class Optimizer(ABC):
    @abstractmethod
    def optimize(
        self,
        bounds: dict[str, tuple[float, float]],
        evaluate: Evaluate,
        *,
        max_evals: int,
        deadline: float,
        progress: Progress | None = None,
    ) -> OptimizerResult:
        raise NotImplementedError


class NelderMeadOptimizer(Optimizer):
    """Small, deterministic Nelder-Mead in normalized [0,1]^n coordinates."""

    def __init__(self, *, step: float = 0.15, seed: int = 0) -> None:
        self.step = step
        self.seed = seed

    def optimize(
        self,
        bounds: dict[str, tuple[float, float]],
        evaluate: Evaluate,
        *,
        max_evals: int,
        deadline: float,
        progress: Progress | None = None,
    ) -> OptimizerResult:
        names = list(bounds)
        lo = [bounds[n][0] for n in names]
        hi = [bounds[n][1] for n in names]
        n = len(names)
        if n == 0:
            return OptimizerResult({}, float("inf"), 0, [])
        history: list[dict[str, object]] = []

        def to_params(x: list[float]) -> dict[str, float]:
            return {name: lo[i] + (hi[i] - lo[i]) * x[i] for i, name in enumerate(names)}

        def score(x: list[float]) -> float:
            if time.time() > deadline or len(history) >= max_evals:
                raise TimeoutError
            params = to_params(x)
            value = float(evaluate(params))
            history.append({"params": params, "score": value})
            if progress:
                progress(params, value)
            return value

        simplex = [[0.5] * n]
        for i in range(n):
            point = [0.5] * n
            point[i] = min(1.0, point[i] + self.step)
            simplex.append(point)
        try:
            scores = [score(p) for p in simplex]
        except TimeoutError:
            best_record = min(history, key=lambda h: float(cast(Any, h["score"])))
            return OptimizerResult(
                best_params=dict(cast(Any, best_record)["params"]),
                best_score=float(cast(Any, best_record)["score"]),
                evaluations=len(history),
                history=history,
            )
        try:
            while len(history) < max_evals and time.time() <= deadline:
                order = sorted(range(n + 1), key=lambda i: scores[i])
                simplex = [simplex[i] for i in order]
                scores = [scores[i] for i in order]
                centroid = [sum(p[j] for p in simplex[:-1]) / n for j in range(n)]
                worst = simplex[-1]
                xr = [max(0.0, min(1.0, c + (c - w))) for c, w in zip(centroid, worst, strict=True)]
                fr = score(xr)
                if fr < scores[0]:
                    xe = [
                        max(0.0, min(1.0, c + 2 * (c - w)))
                        for c, w in zip(centroid, worst, strict=True)
                    ]
                    fe = score(xe)
                    simplex[-1], scores[-1] = (xe, fe) if fe < fr else (xr, fr)
                elif fr < scores[-2]:
                    simplex[-1], scores[-1] = xr, fr
                else:
                    xc = [
                        max(0.0, min(1.0, c + 0.5 * (w - c)))
                        for c, w in zip(centroid, worst, strict=True)
                    ]
                    fc = score(xc)
                    if fc < scores[-1]:
                        simplex[-1], scores[-1] = xc, fc
                    else:
                        best_vertex = simplex[0]
                        for i in range(1, n + 1):
                            simplex[i] = [
                                max(
                                    0.0,
                                    min(
                                        1.0, best_vertex[j] + 0.5 * (simplex[i][j] - best_vertex[j])
                                    ),
                                )
                                for j in range(n)
                            ]
                            scores[i] = score(simplex[i])
        except TimeoutError:
            pass
        best_record = min(history, key=lambda h: float(cast(Any, h["score"])))
        return OptimizerResult(
            best_params=dict(cast(Any, best_record)["params"]),
            best_score=float(cast(Any, best_record)["score"]),
            evaluations=len(history),
            history=history,
        )


class OptunaOptimizer(Optimizer):
    """Optuna TPE backend, used when the optional dependency is installed."""

    def __init__(self, *, seed: int = 0) -> None:
        self.seed = seed

    def optimize(
        self,
        bounds: dict[str, tuple[float, float]],
        evaluate: Evaluate,
        *,
        max_evals: int,
        deadline: float,
        progress: Progress | None = None,
    ) -> OptimizerResult:
        try:
            import optuna
        except ImportError as exc:
            raise AntennaError(
                "Optuna is not installed: pip install antenna-cli[optimize]",
                code=ExitCode.INVALID_INPUT,
                subcode="OPTUNA_MISSING",
            ) from exc
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        history: list[dict[str, object]] = []

        def objective(trial: object) -> float:
            if time.time() > deadline:
                raise TimeoutError
            params = {
                name: float(trial.suggest_float(name, low, high))  # type: ignore[attr-defined]
                for name, (low, high) in bounds.items()
            }
            value = float(evaluate(params))
            history.append({"params": params, "score": value})
            if progress:
                progress(params, value)
            return value

        study = optuna.create_study(
            direction="minimize", sampler=optuna.samplers.TPESampler(seed=self.seed)
        )
        with contextlib.suppress(TimeoutError):
            study.optimize(objective, n_trials=max_evals)
        if not history:
            return OptimizerResult({}, float("inf"), 0, [])
        best_record = min(history, key=lambda h: float(cast(Any, h["score"])))
        return OptimizerResult(
            best_params=dict(cast(Any, best_record)["params"]),
            best_score=float(cast(Any, best_record)["score"]),
            evaluations=len(history),
            history=history,
        )
