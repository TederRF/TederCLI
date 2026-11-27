"""Read-only queries over stored runs. Safe to call while a job is solving."""

from __future__ import annotations

from typing import Any

from ..store import Store


def _flat(d: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flat(v, key + "."))
        elif isinstance(v, (int, float, str, bool)) or v is None:
            out[key] = v
    return out


def compare_runs(store: Store, run_a: str, run_b: str) -> dict[str, Any]:
    a, b = store.get_run(run_a), store.get_run(run_b)
    pa, pb = _flat(a["params"]), _flat(b["params"])
    params = {}
    for k in sorted(set(pa) | set(pb)):
        if pa.get(k) != pb.get(k):
            va, vb = pa.get(k), pb.get(k)
            delta = (
                vb - va if isinstance(va, (int, float)) and isinstance(vb, (int, float)) else None
            )
            params[k] = {"a": va, "b": vb, "delta": delta}
    metrics = {}
    for k in ("f0_ghz", "s11_at_f0_db", "bandwidth_mhz", "gain_dbi", "passed"):
        va, vb = a.get(k), b.get(k)
        delta = (
            vb - va
            if isinstance(va, (int, float))
            and isinstance(vb, (int, float))
            and not isinstance(va, bool)
            else None
        )
        metrics[k] = {"a": va, "b": vb, "delta": delta}
    return {
        "a": {"id": a["id"], "family": a["family"], "engine": a["engine"]},
        "b": {"id": b["id"], "family": b["family"], "engine": b["engine"]},
        "metrics": metrics,
        "params": params,
        "warning": "runs use different engines" if a["engine"] != b["engine"] else None,
    }


def best_runs(
    store: Store,
    *,
    target_ghz: float,
    tol_pct: float = 5.0,
    family: str | None = None,
    simulated_only: bool = False,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Rank stored runs near `target_ghz`: passed first, then lowest frequency error, then S11."""
    runs = store.list_runs(family=family, target_ghz=target_ghz, tol_pct=tol_pct, limit=1000)
    if simulated_only:
        runs = [r for r in runs if r["simulated"]]
    runs.sort(
        key=lambda r: (
            not r["passed"],
            abs(r["f0_ghz"] - target_ghz) / target_ghz,
            r["s11_at_f0_db"],
        )
    )
    return [
        {
            "id": r["id"],
            "family": r["family"],
            "engine": r["engine"],
            "simulated": r["simulated"],
            "passed": r["passed"],
            "f0_ghz": r["f0_ghz"],
            "f0_error_pct": round(abs(r["f0_ghz"] - target_ghz) / target_ghz * 100, 3),
            "s11_at_f0_db": r["s11_at_f0_db"],
            "bandwidth_mhz": r["bandwidth_mhz"],
        }
        for r in runs[:limit]
    ]
